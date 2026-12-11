"""Gemini adapter with bounded, validated server-side academic tools."""
import inspect
import json
from functools import lru_cache

from google import genai
from google.genai import types
from pydantic import ConfigDict, create_model

from core.config import settings
from core.time import today
from services.ai.tools import build_tools, SYSTEM_PROMPT, STYLE, Toolbox, instructions, question

MAX_TOOL_ROUNDS = 4
MAX_TOOL_CALLS = 12


@lru_cache(maxsize=1)
def client():
    return genai.Client(api_key=settings.GEMINI_API_KEY,
        http_options=types.HttpOptions(timeout=15000, retry_options=types.HttpRetryOptions(attempts=1)))


def argument_model(tool):
    fields = {name: (parameter.annotation, parameter.default if parameter.default is not inspect.Parameter.empty else ...)
              for name, parameter in inspect.signature(tool).parameters.items()}
    return create_model(tool.__name__ + 'Arguments', __config__=ConfigDict(extra='forbid'), **fields)


def answer(db, student, text, ctx, history):
    tools, used, proposal, citations = build_tools(db, student, ctx)
    if not tools:
        return None
    functions = {tool.__name__: tool for tool in tools}
    arguments = {name: argument_model(tool) for name, tool in functions.items()}
    declarations = [types.FunctionDeclaration(name=name, description=tool.__doc__,
        parameters_json_schema=arguments[name].model_json_schema()) for name, tool in functions.items()]
    config = types.GenerateContentConfig(system_instruction='\n\n'.join(instructions(ctx)),
        max_output_tokens=1024, tools=[types.Tool(function_declarations=declarations)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    contents = [types.Content(role='model' if row.role == 'assistant' else 'user',
                             parts=[types.Part.from_text(text=row.text)]) for row in history]
    while contents and contents[0].role != 'user':
        contents.pop(0)
    contents.append(types.Content(role='user', parts=[types.Part.from_text(text=question(ctx, student, text))]))
    input_tokens = output_tokens = calls = 0
    for _ in range(MAX_TOOL_ROUNDS):
        response = client().models.generate_content(model=settings.GEMINI_MODEL, contents=contents, config=config)
        usage = response.usage_metadata
        if usage:
            input_tokens += usage.prompt_token_count or 0
            output_tokens += (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
        if not response.candidates:
            return None
        candidate = response.candidates[0]
        content = candidate.content
        if content is None:
            return None
        requested = response.function_calls or []
        if requested:
            calls += len(requested)
            if calls > MAX_TOOL_CALLS:
                return None
            results = []
            for call in requested:
                if call.name not in functions:
                    raise ValueError('Gemini requested an unavailable academic tool')
                values = arguments[call.name].model_validate(call.args or {}).model_dump()
                value = json.loads(functions[call.name](**values))
                results.append(types.Part(function_response=types.FunctionResponse(name=call.name, id=call.id, response={'result': value})))
            # Preserve the original model content, including any thought signatures.
            contents.extend([content, types.Content(role='user', parts=results)])
            continue
        finish = getattr(candidate.finish_reason, 'value', candidate.finish_reason)
        if finish != 'STOP':
            return None
        reply = ''.join(part.text for part in content.parts or [] if part.text and not part.thought).strip()
        if not reply or (not used and not ((ctx.get('rag') or {}).get('registry') and ctx['rag']['registry'].items)):
            return None
        payload = Toolbox(tools, used, proposal, citations).payload()
        return {'kind': 'answer', 'text': reply, 'payload': payload,
                'input_tokens': input_tokens, 'output_tokens': output_tokens}
    return None
