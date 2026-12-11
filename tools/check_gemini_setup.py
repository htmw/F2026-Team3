"""Check Gemini configuration; --live sends a synthetic greeting without a database."""
import argparse
import os
from pathlib import Path
from dotenv import load_dotenv


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    args=parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1]/'backend/.env')
    key=os.getenv('GEMINI_API_KEY','').strip()
    model=os.getenv('GEMINI_MODEL','gemini-3.5-flash-lite').strip()
    print('Gemini API key configured:',bool(key))
    print('Gemini model:',model)
    if not args.live:
        print('Offline only. No provider or database request made.');return 0
    if not key:
        print('Configure GEMINI_API_KEY privately in backend/.env before live verification.');return 2
    from google import genai
    from google.genai import types,errors
    try:
        with genai.Client(api_key=key,http_options=types.HttpOptions(timeout=15000,retry_options=types.HttpRetryOptions(attempts=1))) as client:
            result=client.models.generate_content(model=model,contents='Synthetic AcadMate connectivity check. Reply: Connection successful.',config=types.GenerateContentConfig(max_output_tokens=128))
        if not result.text:print('Provider returned no text.');return 1
        print('Live synthetic Gemini connectivity passed. No student data or database used.');return 0
    except errors.APIError as exc:
        print('Provider request failed: HTTP',exc.code,'(check account access, model and free-tier quota).');return 1


if __name__=='__main__':raise SystemExit(main())
