"""Gemini transport/tool-loop boundaries without network or database access."""
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from google.genai import types, errors
from services.ai import gemini_engine, settings as ai_settings, context
from services import ai


def response(*, name=None, arguments=None, text=None, finish='STOP', signature=None):
    parts=[types.Part(function_call=types.FunctionCall(name=name,args=arguments or {},id='synthetic-call-id'),thought_signature=signature)] if name else [types.Part.from_text(text=text or '')]
    return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role='model',parts=parts),finish_reason=finish)],
        usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=10,candidates_token_count=3,thoughts_token_count=2))


class GeminiEngineTests(unittest.TestCase):
    def setUp(self):
        self.ctx={'engine':'Gemini','settings':{'style':'Concise'},'user':SimpleNamespace(first_name='Synthetic')}
        self.student=SimpleNamespace(name='Synthetic Student')
        self.used=[];self.calls=[]
        def own_record():
            """Read only the authenticated synthetic record."""
            self.calls.append(True);self.used.append('Own record')
            return '{"observed":"synthetic"}'
        self.tool=own_record
        builder=patch.object(gemini_engine,'build_tools',return_value=([own_record],self.used,{},{}))
        builder.start();self.addCleanup(builder.stop)

    def run_responses(self, responses, history=None):
        fake=MagicMock();fake.models.generate_content.side_effect=responses
        with patch.object(gemini_engine,'client',return_value=fake):
            value=gemini_engine.answer(None,self.student,'Explain my record',self.ctx,history or [])
        return value,fake

    def test_actual_function_dispatch_preserves_signatures_roles_and_usage(self):
        history=[SimpleNamespace(role='user',text='Earlier question'),SimpleNamespace(role='assistant',text='Earlier answer')]
        first=response(name='own_record',signature=b'test-signature')
        result,fake=self.run_responses([first,response(text='Your recorded next step is ready to discuss.')],history)
        self.assertEqual(len(self.calls),1)
        self.assertEqual(result['payload']['sources'],['Own record'])
        self.assertEqual(result['input_tokens'],20)
        self.assertEqual(result['output_tokens'],10)
        contents=fake.models.generate_content.call_args.kwargs['contents']
        self.assertEqual(contents[1].role,'model')
        self.assertEqual(contents[-2].parts[0].thought_signature,b'test-signature')
        self.assertEqual(contents[-1].parts[0].function_response.response,{'result':{'observed':'synthetic'}})
        self.assertEqual(contents[-1].parts[0].function_response.id,'synthetic-call-id')
        self.assertTrue(fake.models.generate_content.call_args.kwargs['config'].automatic_function_calling.disable)

    def test_unknown_functions_and_injected_student_ids_are_rejected(self):
        for name,args in [('write_grades',{}),('own_record',{'student_id':999})]:
            with self.subTest(name=name):
                with self.assertRaises(ValueError):self.run_responses([response(name=name,arguments=args)])
        self.assertEqual(self.calls,[])

    def test_tool_loop_and_output_are_bounded(self):
        result,fake=self.run_responses([response(name='own_record') for _ in range(gemini_engine.MAX_TOOL_ROUNDS)])
        self.assertIsNone(result)
        self.assertEqual(fake.models.generate_content.call_count,gemini_engine.MAX_TOOL_ROUNDS)
        self.assertEqual(fake.models.generate_content.call_args.kwargs['config'].max_output_tokens,1024)

    def test_empty_blocked_truncated_and_ungrounded_answers_fall_back(self):
        for item in [types.GenerateContentResponse(),response(text='Unsupported claim'),response(text='Partial text',finish='MAX_TOKENS')]:
            result,_=self.run_responses([item]);self.assertIsNone(result)

    def test_no_available_tools_does_not_call_provider(self):
        with patch.object(gemini_engine,'build_tools',return_value=([],[],{},{})),patch.object(gemini_engine,'client',side_effect=AssertionError('No data')):
            self.assertIsNone(gemini_engine.answer(None,self.student,'Hello',self.ctx,[]))

    def test_quota_timeout_and_provider_errors_preserve_rules_fallback(self):
        for error in (errors.ClientError(429,{'error':{'message':'Synthetic quota failure','status':'RESOURCE_EXHAUSTED'}}),TimeoutError('Synthetic timeout'),RuntimeError('Synthetic provider failure')):
            with patch.object(gemini_engine,'answer',side_effect=error),patch('services.ai.rules_engine.answer',return_value={'text':'Ask your advisor.','payload':{}}),self.assertLogs('services.ai',level='WARNING'):
                result=ai._engine_answer(None,self.student,'test','Hello',self.ctx,[])
            self.assertEqual(result['engine'],'Rules')

    def test_legacy_settings_normalize_without_a_claude_key(self):
        cfg=ai_settings.merge(deepcopy(ai_settings.DEFAULTS),{'engine':'Claude'})
        self.assertEqual(cfg['engine'],'Gemini')
        from core.config import settings
        with patch.object(settings,'GEMINI_API_KEY',None),patch.object(settings,'ANTHROPIC_API_KEY','unused-legacy-key'):
            self.assertEqual(context.engine_name(cfg),'Rules')


if __name__=='__main__':unittest.main()
