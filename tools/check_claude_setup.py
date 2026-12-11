"""Check Claude configuration without a database. --live sends only a synthetic greeting."""
import argparse
import os
from pathlib import Path

from dotenv import load_dotenv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Explicitly send a small synthetic provider request')
    args = parser.parse_args()
    load_dotenv(Path(__file__).resolve().parents[1] / 'backend/.env')
    configured = bool(os.getenv('ANTHROPIC_API_KEY', '').strip())
    print('Claude API key configured:', 'yes' if configured else 'no')
    for name in ('ACADMATE_AI_SUPPORT_ENABLED', 'ACADMATE_AI_GUIDANCE_ENABLED'):
        print(name + ':', os.getenv(name, 'false').lower() == 'true')
    if not args.live:
        print('Offline check only. No database or provider request made.')
        return 0
    if not configured:
        print('Live check not run. Configure ANTHROPIC_API_KEY locally; never paste it into chat.')
        return 2
    import anthropic
    try:
        client = anthropic.Anthropic(timeout=30, max_retries=0)
        result = client.messages.create(model='claude-opus-5-5', max_tokens=128,
            messages=[{'role': 'user', 'content': 'Synthetic AcadMate connectivity check. Reply with: Connection successful.'}])
        if not any(getattr(block, 'text', '').strip() for block in result.content):
            print('Live check failed: provider returned no text.')
            return 1
        print('Live synthetic connectivity check passed. No student data or database was used.')
        return 0
    except anthropic.APIError as exc:
        print('Live check failed:', type(exc).__name__, 'HTTP', getattr(exc, 'status_code', 'unavailable'))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
