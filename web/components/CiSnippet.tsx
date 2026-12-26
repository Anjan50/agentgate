"use client";
import { useEffect, useState } from "react";
import { Copy } from "@/components/Copy";

// The workflow needs this site's own address, which is only known in the browser.
export function CiSnippet() {
  const [origin, setOrigin] = useState("https://YOUR-AGENTGATE-SITE");
  useEffect(() => setOrigin(window.location.origin), []);
  const text = `name: AgentGate
on: pull_request

jobs:
  gate:
    runs-on: ubuntu-latest
    steps:
      - name: Scan the skill with AgentGate
        run: |
          GATE=${origin}
          TARGET="https://github.com/\${{ github.repository }}/tree/\${{ github.event.pull_request.head.sha }}/skills/my-skill"
          # The free scan server may be asleep, so the first call retries while it wakes up.
          ID=$(curl -sf --retry 12 --retry-delay 10 --retry-all-errors \\
                 -H 'Content-Type: application/json' \\
                 -d "{\\"kind\\":\\"repo\\",\\"url\\":\\"$TARGET\\"}" "$GATE/api/gate/scans" | jq -r '.id // empty' || true)
          if [ -z "$ID" ]; then echo "AgentGate did not accept the scan. Is the scanner switched off?"; exit 1; fi
          for try in $(seq 60); do
            RESULT=$(curl -sf "$GATE/api/gate/scans/$ID")
            STATUS=$(echo "$RESULT" | jq -r .status)
            if [ "$STATUS" = done ] || [ "$STATUS" = error ]; then break; fi
            sleep 5
          done
          echo "Report: $GATE/scans/$ID"
          echo "$RESULT" | jq -r '"Verdict: \\(.verdict)  risk \\(.score)", (.decision.fail_reasons[]? | "  - " + .)'
          [ "$STATUS" = done ] && [ "$(echo "$RESULT" | jq -r .verdict)" != fail ]`;
  return (
    <div className="copyline">
      <pre><code>{text}</code></pre>
      <Copy text={text} />
    </div>
  );
}
