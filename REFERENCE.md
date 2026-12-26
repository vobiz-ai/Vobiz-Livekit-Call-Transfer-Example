# Reference: LiveKit call transfer: send callers to staff

The details behind this example. To set it up and run it, start with the [README](./README.md).

## How it works

The agent is a standard LiveKit Agents worker. It exposes one LLM-callable tool, `transfer_call`, and the model decides when to invoke it based on what the caller says. There is no menu, no DTMF, and no state machine — the transfer is one tool call.

```
Caller picks up
      ↓
Agent greets: "Welcome to Vobiz. How can I help?"
      ↓
Caller: "Transfer me to billing"
      ↓
LLM invokes transfer_call("billing")
      ↓
_resolve_transfer_uri() maps "billing" → sip:+15550002222@<VOBIZ_SIP_DOMAIN>
      ↓
_find_sip_participant() locates the caller's SIP participant identity
      ↓
api.TransferSIPParticipantRequest → LiveKit sends SIP REFER to the Vobiz trunk
      ↓
Vobiz cold-transfers the call to +15550002222
      ↓
Agent session ends; caller and destination are connected directly
```

Two paths lead into this flow, and the entrypoint handles both:

- **Outbound.** `make_call.py` creates an agent dispatch carrying `{"phone_number": "+1..."}` as metadata. The entrypoint parses that metadata, starts the session, and then calls `api.CreateSIPParticipantRequest` with `wait_until_answered=True`, so the agent speaks only once the callee has actually picked up. The SIP participant is given the identity `sip_<number>`, which is the same identity `_find_sip_participant()` reconstructs later when it needs a transfer target.
- **Inbound.** With no dispatch metadata, the entrypoint logs a warning and skips the dial step. The caller is already in the room, `Agent.on_enter()` fires the greeting, and `_find_sip_participant()` falls back to iterating `room.remote_participants` to find the caller.

## Architecture

| File | Responsibility |
|------|----------------|
| `agent.py` | The whole agent. Defines `DEPARTMENTS`, the `_resolve_transfer_uri()` helper, the `TransferTools` tool context holding `transfer_call`, the `CallTransferAgent` persona and greeting, and the `entrypoint()` that wires up STT/LLM/TTS and handles the inbound and outbound paths. |
| `make_call.py` | Standalone dispatcher for testing the outbound path. Validates the `--to` number, builds a unique room name, and creates an agent dispatch for `call-transfer-agent` with the phone number in the metadata. |
| `.env.example` | Template for every credential and transfer destination. Copy to `.env`. |
| `requirements.txt` | Pinned floor versions for `livekit-agents`, the OpenAI/Deepgram/Silero/noise-cancellation plugins, and `python-dotenv`. |
| `.gitignore` | Keeps `.env`, virtualenvs, and bytecode out of version control. |
| `LICENSE` | MIT license text. |

Inside `agent.py` the moving parts are small and worth naming individually:

| Component | Purpose |
|-----------|---------|
| `DEPARTMENTS` | Module-level dict mapping `sales` / `billing` / `support` to E.164 numbers read from `TRANSFER_*` environment variables, each with a hardcoded fallback default. |
| `_resolve_transfer_uri(destination)` | Turns a department name or raw number into a SIP URI. Strips `tel:` / `sip:` prefixes, passes through anything already containing `@`, appends `VOBIZ_SIP_DOMAIN` when set, and otherwise falls back to a bare `tel:` URI. |
| `TransferTools` | An `llm.ToolContext` holding the call's `JobContext` and the dialed number, so the tool can identify the participant to transfer. |
| `TransferTools.transfer_call` | The single `@llm.function_tool`. Resolves the URI, finds the SIP participant, issues the transfer, and returns a plain-language success or failure string back to the model. |
| `TransferTools._find_sip_participant` | Returns `sip_<phone_number>` on the outbound path, or the first remote participant's identity on the inbound path. |
| `CallTransferAgent` | System instructions (departments, confirm-once-then-transfer, keep it short) plus the `on_enter()` greeting. |
| `entrypoint(ctx)` | Parses dispatch metadata, builds the `AgentSession` with Deepgram `nova-3` STT, OpenAI `gpt-4o-mini` LLM, OpenAI `tts-1` TTS, Silero VAD and telephony noise cancellation, then dials if a number was supplied. |

## Running it

The agent worker and the dispatcher are two separate processes. Run them in two terminals, both with the virtualenv active and both from the repository directory.

**Terminal 1 — start the worker.**

```bash
source .venv/bin/activate
python agent.py start
```

You should see the worker register:

```
INFO  registered worker  id=AW_...  agent_name=call-transfer-agent
```

The worker now idles, waiting for a job. For an inbound-only setup, point your Vobiz number at a LiveKit inbound trunk with a dispatch rule for `call-transfer-agent`; the worker will pick up the call and `on_enter()` will greet the caller.

To iterate on the prompt with hot reload, use `python agent.py dev` instead of `start`. To talk to the agent from your laptop without a phone at all, `python agent.py console` runs the session against your microphone — although the transfer tool has no SIP participant to act on in that mode.

**Terminal 2 — place an outbound call.**

```bash
source .venv/bin/activate
python make_call.py --to +15550008888
```

`make_call.py` takes a single argument, `--to`. The agent name is fixed to `call-transfer-agent` inside the script, matching `WorkerOptions(agent_name=...)` in `agent.py`; there is no flag to override it. Expected output:

```
Agent  : call-transfer-agent
Calling: +15550008888
Room   : call-transfer-agent-15550008888-4821
--------------------------------------------------
Dispatched — ID: AD_...
Agent is dialing. Watch the agent terminal for logs.
```

**Terminal 1 — what you should observe.**

```
INFO  Room: call-transfer-agent-15550008888-4821
INFO  Dialing +15550008888 …
INFO  Call answered.
INFO  Initiating transfer to billing  →  sip:+15550002222@xxxx.sip.vobiz.ai
```

**Test the transfer.** When the agent picks up, say any of:

- "Transfer me to sales"
- "Connect me to billing"
- "Can I speak to support please"
- "Transfer to +15550009999" — a raw E.164 number also works, and is passed straight through

The agent should confirm the destination once and then transfer immediately. Your phone drops out of the LiveKit session and rings through to the destination.

## Transfer reference

### Destination resolution

`_resolve_transfer_uri()` is the whole routing table. It lowercases the destination, looks it up in `DEPARTMENTS`, and falls through to treating the input as a literal number when there is no match.

| Spoken destination | Lookup | Resolves to (with `VOBIZ_SIP_DOMAIN=xxxx.sip.vobiz.ai`) |
|--------------------|--------|--------------------------------------------------------|
| `sales` | `DEPARTMENTS["sales"]` ← `TRANSFER_SALES` | `sip:+15550001111@xxxx.sip.vobiz.ai` |
| `billing` | `DEPARTMENTS["billing"]` ← `TRANSFER_BILLING` | `sip:+15550002222@xxxx.sip.vobiz.ai` |
| `support` | `DEPARTMENTS["support"]` ← `TRANSFER_SUPPORT` | `sip:+15550003333@xxxx.sip.vobiz.ai` |
| `+15550009999` | No match — used literally | `sip:+15550009999@xxxx.sip.vobiz.ai` |
| `sip:+15550009999@other.example` | Already contains `@` — passed through | `sip:+15550009999@other.example` |
| Any of the above, with `VOBIZ_SIP_DOMAIN` unset | — | `tel:+1…` (the trunk must resolve it) |

Three behaviors are easy to miss:

- Matching is exact after `.lower()`. `"Billing"` works; `"the billing team"` does not, and would be treated as a literal destination. The system prompt is what keeps the model passing clean single-word department names.
- `tel:` and `sip:` prefixes are stripped before the URI is rebuilt, so the model can hand over `tel:+15550009999` without breaking anything.
- The tool signature is `transfer_call(destination: str = "support")`, so a transfer request with no discernible destination lands on support rather than failing.

### LiveKit API surface used

| API | Where | Purpose |
|-----|-------|---------|
| `api.TransferSIPParticipantRequest` | `transfer_call()` | Issues the cold transfer. Fields used: `room_name`, `participant_identity`, `transfer_to`, `play_dialtone`. |
| `ctx.api.sip.transfer_sip_participant(...)` | `transfer_call()` | Sends the request; LiveKit emits the SIP REFER. |
| `api.CreateSIPParticipantRequest` | `entrypoint()` | Places the outbound leg. Fields used: `room_name`, `sip_trunk_id`, `sip_call_to`, `participant_identity`, `wait_until_answered`. |
| `api.CreateAgentDispatchRequest` | `make_call.py` | Dispatches a job to the named agent with the phone number as JSON metadata. |
| `agents.WorkerOptions(agent_name=...)` | `agent.py` | Registers the worker under `call-transfer-agent` so explicit dispatch can target it. |
| `@llm.function_tool` on `llm.ToolContext` | `TransferTools` | Exposes `transfer_call` to the model. |

`play_dialtone` is set to `False`, so the caller hears silence during the REFER. Set it to `True` in `transfer_call()` if you would rather they hear ringback:

```python
play_dialtone=True   # caller hears ringback while the transfer completes
```

### Adding a department

Add the environment variable and the dictionary entry, then mention the department in the agent's instructions so the model knows to offer it.

```bash
# .env
TRANSFER_HR=+15550004444
```

```python
# agent.py
DEPARTMENTS: dict[str, str] = {
    "sales":   os.getenv("TRANSFER_SALES",   "+15550001111"),
    "billing": os.getenv("TRANSFER_BILLING", "+15550002222"),
    "support": os.getenv("TRANSFER_SUPPORT", "+15550003333"),
    "hr":      os.getenv("TRANSFER_HR",      "+15550004444"),   # ← add this
}
```
