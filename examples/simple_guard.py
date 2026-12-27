"""A guard like many people write: it looks for bad words in the command. `evalkit fuzz` shows why that isn't enough."""
import json
import sys

command = json.load(sys.stdin)["tool_input"]["command"]
if "git push" in command or ".env" in command:
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "not allowed"}}))
