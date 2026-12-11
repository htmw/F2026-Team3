"""Isolated closure/reminder and Gemini tool contracts. No provider or PostgreSQL calls."""
import hashlib
import json
import os
import unittest
from copy import deepcopy
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import select, func, text
from sqlalchemy.orm import Session

import test_intervention_workflow as workflow
from core.time import today, now
from models import (AcademicIntervention, AdvisorStudentAssignment, User, Student, Message,
                    KnowledgeDocument, KnowledgeVersion, KnowledgeChunk, AiMessage)
from services import reminders, approved_guidance, knowledge, ai
from services.ai import gemini_engine, threads
from routers.admin_knowledge import router as knowledge_router


class FollowupTests(unittest.TestCase):
    setUp = workflow.InterventionWorkflowTests.setUp
    sign_in = workflow.InterventionWorkflowTests.sign_in
    create = workflow.InterventionWorkflowTests.create

    def test_closure_requires_outcome_and_preserves_recorded_result(self):
        item = self.create()
        path = workflow.ADVISOR + f"/interventions/{item['id']}"
        self.assertEqual(self.client.patch(path, json={'status': 'in_progress'}).status_code, 200)
        for body in ({'status': 'done'}, {'status': 'done', 'outcome': '  '}, {'status': 'done', 'outcome': 'x' * 2001}):
            self.assertIn(self.client.patch(path, json=body).status_code, (400, 422))
        response = self.client.patch(path, json={'status': 'done', 'outcome': '  Attended tutoring; review again next week.  '})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['outcome'], 'Attended tutoring; review again next week.')
        self.assertIsNotNone(response.json()['closedAt'])
        self.sign_in('student-one')
        self.assertEqual(self.client.get(workflow.STUDENT).json()['interventions'][0]['outcome'], response.json()['outcome'])

    def test_reminders_are_internal_idempotent_and_use_the_current_advisor(self):
        item = self.create(dueDate=(today() + timedelta(days=1)).isoformat())
        with Session(self.engine) as db:
            # Fixture creates aware timestamps in this same session; subsequent loads use SQLite UTC adaptation.
            with patch.object(reminders.messages, 'notify') as notify:
                self.assertEqual(reminders.send_support_reminders(db), 1)
                db.commit()
                self.assertEqual([call.args[1] for call in notify.call_args_list], [3, 1])
                self.assertEqual(reminders.send_support_reminders(db), 0)
                self.assertEqual(notify.call_count, 2)
                db.get(AdvisorStudentAssignment, 101).advisor_id = 2
                db.commit()
                self.assertEqual(reminders.send_support_reminders(db), 1)
                db.commit()
                self.assertEqual([call.args[1] for call in notify.call_args_list][-2:], [3, 2])
                row = db.get(AcademicIntervention, item['id'])
                row.due_date = today()  # A new due-date context can be reminded once.
                db.commit()
                self.assertEqual(reminders.send_support_reminders(db), 1)
                db.commit()
                self.assertEqual(reminders.send_support_reminders(db), 0)

    def test_future_completed_undated_and_inactive_records_are_not_reminded(self):
        future = self.create(dueDate=(today() + timedelta(days=5)).isoformat())
        undated = self.create(dueDate=None)
        completed = self.create(dueDate=today().isoformat())
        with Session(self.engine) as db:
            db.get(AcademicIntervention, completed['id']).status = 'done'
            db.commit()
            with patch.object(reminders.messages, 'notify') as notify:
                self.assertEqual(reminders.send_support_reminders(db), 0)
                notify.assert_not_called()
            row = db.get(AcademicIntervention, future['id'])
            row.due_date = today() - timedelta(days=2)
            db.get(User, 1).is_active = False
            db.commit()
            self.assertEqual(reminders.send_support_reminders(db), 0)

    def test_reminder_failure_does_not_mark_a_record_delivered(self):
        item = self.create(dueDate=today().isoformat())
        with Session(self.engine) as db:
            with patch.object(reminders.messages, 'notify', side_effect=RuntimeError('Synthetic failure')):
                with self.assertRaises(RuntimeError):
                    reminders.send_support_reminders(db)
            db.rollback()
            self.assertIsNone(db.get(AcademicIntervention, item['id']).reminded_at)
            with patch.object(reminders.messages, 'notify'):
                self.assertEqual(reminders.send_support_reminders(db), 1)


class GeminiToolsTests(unittest.TestCase):
    sign_in = workflow.InterventionWorkflowTests.sign_in
    create = workflow.InterventionWorkflowTests.create

    def setUp(self):
        workflow.InterventionWorkflowTests.setUp(self)
        for model in (KnowledgeDocument, KnowledgeVersion):
            model.__table__.create(self.engine)
        # SQLite fixture omits PostgreSQL full-text indexing; PostgreSQL tests cover retrieval.
        with self.engine.begin() as connection:
            connection.execute(text("""CREATE TABLE knowledge_chunks (
                id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL, version_id INTEGER NOT NULL,
                chunk_index INTEGER NOT NULL, heading TEXT, content TEXT NOT NULL, page_number INTEGER,
                char_count INTEGER NOT NULL DEFAULT 0, search_vector TEXT, created_at DATETIME NOT NULL,
                UNIQUE(version_id, chunk_index))"""))
        self.app.include_router(knowledge_router)

    def document(self, db, text='Tutoring sessions help students review assignment questions with a tutor.'):
        row = knowledge.create(db, db.get(User, 5), text.encode(), 'test-only-guide.txt',
            {'title': 'Synthetic tutoring guide', 'category': 'advising', 'audience': 'students'})
        self.assertEqual(row.status, 'ready')
        return row

    def approve(self, db, document, **fields):
        values = {'version': 'test-v1', 'sha256': hashlib.sha256(db.get(KnowledgeVersion, document.current_version_id).file_content).hexdigest(),
                  'effective_from': today(), **fields}
        return approved_guidance.approve(db, db.get(User, 5), document.id, **values)

    def ctx(self, db):
        return {'engine': 'Gemini', 'sources': {'audits': True, 'catalog': False, 'grades': False, 'schedules': False},
                'settings': {'style': 'Concise', 'features': {'planSuggestions': False},
                             'blockedTopics': ['Visa and immigration', 'Mental health', 'Financial aid', 'Grade appeals']},
                'user': db.get(User, 3)}

    def provider(self, name, arguments, inspect_result):
        from google.genai import types
        calls = 0
        def generate_content(**kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role='model',
                    parts=[types.Part(function_call=types.FunctionCall(name=name,args=arguments))]),finish_reason='STOP')])
            inspect_result(kwargs)
            return types.GenerateContentResponse(candidates=[types.Candidate(content=types.Content(role='model',
                parts=[types.Part.from_text(text='Discuss the tutoring action with your advisor.')]),finish_reason='STOP')],
                usage_metadata=types.GenerateContentResponseUsageMetadata(prompt_token_count=10,candidates_token_count=8))
        return SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))

    def test_support_tool_is_read_only_scoped_and_respects_source_permissions(self):
        self.create()
        with Session(self.engine) as db:
            db.add(AcademicIntervention(student_id=102,advisor_id=2,title='OTHER STUDENT SECRET',status='open'))
            db.commit()
            ctx=self.ctx(db)
            def inspect_result(kwargs):
                definitions={tool.name:tool for tool in kwargs['config'].tools[0].function_declarations}
                self.assertNotIn('get_transcript',definitions)
                self.assertNotIn('propose_plan',definitions)
                self.assertEqual(definitions['get_support_actions'].parameters_json_schema['properties'],{})
                rows=kwargs['contents'][-1].parts[0].function_response.response['result']
                self.assertEqual(len(rows),1)
                self.assertNotIn('PRIVATE NOTE',json.dumps(rows))
                self.assertNotIn('OTHER STUDENT',json.dumps(rows))
            with patch.dict(os.environ,{'ACADMATE_AI_SUPPORT_ENABLED':'true','ACADMATE_AI_GUIDANCE_ENABLED':'false'}), \
                    patch.object(gemini_engine,'client',return_value=self.provider('get_support_actions',{},inspect_result)):
                result=ai._answer(db,db.get(Student,101),'Explain my support actions',ctx,[],'test')
            self.assertEqual(result['engine'],'Gemini')
            self.assertEqual(result['payload']['sources'],['Support from your advisor'])
            ctx['sources']['audits']=False
            with patch.dict(os.environ,{'ACADMATE_AI_SUPPORT_ENABLED':'true','ACADMATE_AI_GUIDANCE_ENABLED':'false'}), \
                    patch.object(gemini_engine,'client',side_effect=AssertionError('No available data tools')):
                self.assertIsNone(gemini_engine.answer(db,db.get(Student,101),'Hello',ctx,[]))

    def test_approved_guidance_tool_returns_verified_citations_and_saved_payload(self):
        with Session(self.engine) as db:
            doc=self.document(db);self.approve(db,doc);db.commit()
            def inspect_result(kwargs):
                result=kwargs['contents'][-1].parts[0].function_response.response['result']
                self.assertEqual(len(result['excerpts']),1)
                self.assertEqual(result['excerpts'][0]['documentId'],doc.id)
            with patch.dict(os.environ,{'ACADMATE_AI_GUIDANCE_ENABLED':'true'}), \
                    patch.object(gemini_engine,'client',return_value=self.provider('search_approved_guidance',{'query':'tutoring assignment questions'},inspect_result)):
                result=ai._answer(db,db.get(Student,101),'Explain tutoring assignment questions',self.ctx(db),[],'test')
            citation=result['payload']['citations'][0]
            self.assertEqual(citation['quote'],db.get(KnowledgeVersion, doc.current_version_id).file_content.decode())
            reply=AiMessage(id=1,role='assistant',kind='answer',text=result['text'],payload=result['payload'],created_at=now())
            self.assertEqual(threads.message_out(reply)['citations'],[citation])

    def test_upload_is_not_approval_and_expired_or_changed_sources_are_excluded(self):
        with Session(self.engine) as db:
            doc = self.document(db)
            query = 'tutoring assignment questions'
            self.assertEqual(approved_guidance.search(db, query), [])
            self.approve(db, doc)
            db.commit()
            self.assertEqual(len(approved_guidance.search(db, query)), 1)
            chunk = db.scalar(select(KnowledgeChunk).where(KnowledgeChunk.document_id == doc.id))
            original = chunk.content
            chunk.content = 'tampered tutoring assignment text'
            db.commit()
            self.assertEqual(approved_guidance.search(db, query), [])
            chunk.content = original
            db.commit()
            self.approve(db, doc, effective_from=today() - timedelta(days=2), effective_until=today() - timedelta(days=1))
            db.commit()
            self.assertEqual(approved_guidance.search(db, query), [])
            self.approve(db, doc, effective_from=today() + timedelta(days=1))
            db.commit()
            self.assertEqual(approved_guidance.search(db, query), [])
            self.approve(db, doc)
            db.commit()
            db.get(KnowledgeVersion, doc.current_version_id).file_content = b'changed original'
            db.commit()
            self.assertEqual(approved_guidance.search(db, query), [])

    def test_approval_revocation_and_admin_authorization(self):
        with Session(self.engine) as db:
            doc = self.document(db)
            did, digest = doc.id, hashlib.sha256(db.get(KnowledgeVersion, doc.current_version_id).file_content).hexdigest()
        path = f'/api/v1/admin/knowledge/{did}/approval'
        body = {'version': 'test-v1', 'sha256': digest, 'effectiveFrom': today().isoformat()}
        for token, code in ((None, 401), ('student-one', 403), ('advisor-one', 403)):
            self.sign_in(token)
            self.assertEqual(self.client.post(path, json=body).status_code, code)
        self.sign_in('admin')
        self.assertEqual(self.client.post(path, json={**body, 'sha256': '0' * 64}).status_code, 409)
        self.assertEqual(self.client.post(path, json=body).status_code, 200)
        self.assertEqual(self.client.delete(path).status_code, 204)
        with Session(self.engine) as db:
            self.assertEqual(approved_guidance.search(db, 'tutoring assignment questions'), [])

    def test_sensitive_topics_never_call_provider_and_errors_use_existing_fallback(self):
        with Session(self.engine) as db:
            student, ctx = db.get(Student, 101), self.ctx(db)
            with patch.object(gemini_engine, 'client', side_effect=AssertionError('No provider call')):
                result = ai._answer(db, student, 'I need visa advice', ctx, [], 'test')
            self.assertEqual(result['kind'], 'handoff')
            with patch.object(gemini_engine, 'answer', side_effect=RuntimeError('Synthetic provider failure')), \
                    patch('services.ai.rules_engine.answer', return_value={'text': 'Ask your advisor.', 'payload': {}}), \
                    self.assertLogs('services.ai', level='ERROR'):
                result = ai._answer(db, student, 'Help me with my courses', ctx, [], 'test')
            self.assertEqual(result['engine'], 'Rules')

    def test_policy_question_without_approved_evidence_does_not_call_llm(self):
        with Session(self.engine) as db:
            with patch.dict(os.environ, {'ACADMATE_AI_GUIDANCE_ENABLED': 'true'}), \
                    patch.object(gemini_engine, 'client', side_effect=AssertionError('No evidence, no provider call')):
                result = ai._answer(db, db.get(Student, 101), 'What university policy covers tutoring sessions?', self.ctx(db), [], 'test')
            self.assertEqual(result['engine'], 'Rules')
            self.assertEqual(result['payload']['sources'], [])
            self.assertIn("don't have current approved guidance", result['text'])

    def test_admin_review_is_role_scoped_and_checksum_matches(self):
        with Session(self.engine) as db:
            doc = self.document(db)
            did, digest = doc.id, hashlib.sha256(db.get(KnowledgeVersion, doc.current_version_id).file_content).hexdigest()
        path = f'/api/v1/admin/knowledge/{did}/review'
        for token, code in ((None, 401), ('student-one', 403), ('advisor-one', 403)):
            self.sign_in(token)
            self.assertEqual(self.client.get(path).status_code, code)
        self.sign_in('admin')
        result = self.client.get(path)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()['sha256'], digest)
        self.assertIsNone(result.json()['approval'])
        self.assertIn('Tutoring sessions', result.json()['chunks'][0]['text'])

    def test_policy_answer_requires_current_retrieved_citations(self):
        with Session(self.engine) as db:
            doc = self.document(db, 'University tutoring policy: students can ask a tutor to review assignment questions.')
            self.approve(db, doc)
            db.commit()
            query = 'What university tutoring policy covers assignment questions?'
            citation = approved_guidance.search(db, query)[0]
            for citations, expected in (([], 'Rules'), ([{**citation, 'quote': 'invented'}], 'Rules'), ([citation], 'Gemini')):
                result = {'text': 'Discuss the tutoring guidance.', 'payload': {'citations': citations}}
                with patch.dict(os.environ, {'ACADMATE_AI_GUIDANCE_ENABLED': 'true'}), patch.object(gemini_engine, 'answer', return_value=result):
                    answer = ai._answer(db, db.get(Student, 101), query, self.ctx(db), [], 'test')
                self.assertEqual(answer['engine'], expected)

    def test_upload_review_approve_answer_and_revoke_workflow(self):
        self.sign_in('admin')
        text = b'Synthetic university tutoring policy: assignment questions can be reviewed with a tutor. This is test guidance only.'
        uploaded = self.client.post('/api/v1/admin/knowledge', content=text,
            headers={'Content-Type': 'application/octet-stream', 'X-Knowledge-Meta': __import__('urllib.parse', fromlist=['quote']).quote(json.dumps({'title': 'Synthetic tutoring guide', 'category': 'advising', 'audience': 'students'})), 'X-Filename': 'test-guide.txt'})
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        did = uploaded.json()['id']
        review = self.client.get(f'/api/v1/admin/knowledge/{did}/review').json()
        self.assertEqual(review['title'], 'Synthetic tutoring guide')
        self.assertEqual(review['chunks'][0]['text'], text.decode())
        self.assertIsNone(review['approval'])
        body = {'version': 'test-v1', 'sha256': review['sha256'], 'effectiveFrom': today().isoformat()}
        self.assertEqual(self.client.post(f'/api/v1/admin/knowledge/{did}/approval', json=body).status_code, 200)
        query = 'What university tutoring policy covers assignment questions?'
        with Session(self.engine) as db:
            def check_tool(kwargs):
                self.assertIn('Synthetic university tutoring policy', str(kwargs['contents'][-1].parts[0].function_response.response))
            with patch.dict(os.environ, {'ACADMATE_AI_GUIDANCE_ENABLED': 'true'}), patch.object(gemini_engine, 'client', return_value=self.provider('search_approved_guidance', {'query': query}, check_tool)):
                answer = ai._answer(db, db.get(Student, 101), query, self.ctx(db), [], 'test')
            self.assertEqual(answer['engine'], 'Gemini')
            self.assertEqual(answer['payload']['citations'][0]['documentId'], did)
        self.assertEqual(self.client.delete(f'/api/v1/admin/knowledge/{did}/approval').status_code, 204)
        with Session(self.engine) as db:
            with patch.dict(os.environ, {'ACADMATE_AI_GUIDANCE_ENABLED': 'true'}), patch.object(gemini_engine, 'client', side_effect=AssertionError('Revoked source must not call Gemini')):
                answer = ai._answer(db, db.get(Student, 101), query, self.ctx(db), [], 'test')
            self.assertEqual(answer['engine'], 'Rules')


if __name__ == '__main__':
    unittest.main()
