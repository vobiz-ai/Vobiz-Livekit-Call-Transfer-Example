# Vobiz + LiveKit — Call Transfer Agent (SIP REFER)

A LiveKit voice agent that answers a call, understands who the caller wants, and hands the call off to a department or an arbitrary E.164 number with a SIP REFER over a Vobiz SIP trunk.

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![LiveKit Agents](https://img.shields.io/badge/LiveKit%20Agents-1.5%2B-1FD5A6)](https://docs.livekit.io/agents/)
[![Docs](https://img.shields.io/badge/Docs-docs.vobiz.ai-0B7285)](https://docs.vobiz.ai)

---

## Overview

Most voice agents eventually reach a request they should not answer themselves — a pricing negotiation, a disputed invoice, an escalation that needs a named engineer. The correct behaviour at that point is to get the caller to a human quickly and then get out of the way. This repository is a complete, runnable example of exactly that: a receptionist agent that greets a caller, works out where they need to go, and releases the call to that destination.

The handoff mechanism is a **cold transfer**, implemented as a **SIP REFER**. The agent asks LiveKit to transfer the SIP participant; LiveKit emits a `REFER` on the SIP leg; Vobiz accepts the REFER and re-routes the call to the destination number on the PSTN. Once the REFER is accepted, the agent and the media path through LiveKit drop out entirely — the caller and the destination are connected directly, and no LiveKit or agent resources remain in the audio path. That is the defining property of a cold transfer, and it is why cold transfer is the cheapest and most robust way to reach a human.

It is worth being precise about the distinction, because it drives almost every design decision here:

- **Cold transfer (blind transfer)** — what this repository does. The agent announces the transfer, issues the REFER, and disconnects. Nobody briefs the destination; the destination's phone rings as if the caller had dialled it directly. If the destination is busy or does not answer, the outcome is whatever that destination's own call handling does — voicemail, ring-out, its own IVR. The agent is gone and cannot intervene.
- **Warm transfer (attended transfer)** — not what this repository does. The agent would place a second call to the destination, stay on the line to brief them ("I have Maria calling about invoice 4471"), and only then bridge the two parties, keeping all three legs alive during the handover. That requires holding the caller, managing a second outbound leg, and bridging — considerably more moving parts and cost, in exchange for context transfer and a graceful fallback when nobody picks up.

Choose cold transfer when the destination is a queue, a hunt group, or an IVR that will handle the caller correctly on its own — which covers the large majority of "connect me to billing" requests. Reach for warm transfer when the human on the other end needs to be briefed before they speak.

By the end of this walkthrough you will have a worker running locally, registered with LiveKit under the agent name `call-transfer-agent`, able to place an outbound call through your Vobiz trunk and transfer it on a spoken request. The whole surface is two Python files and an `.env`.

## What you can build with it

- **AI receptionist / front desk.** Answer every inbound call, qualify the intent in one turn, and route to sales, billing, or support without a touch-tone menu.
- **After-hours escalation.** An agent takes the call out of hours, decides whether it is genuinely urgent, and cold-transfers real emergencies to the on-call mobile while everything else goes to voicemail.
- **Outbound campaign with a live handoff.** Dial a list, have the agent qualify the lead, and transfer only the interested prospects into the sales hunt group — the rep only ever picks up pre-qualified calls.
- **Overflow relief for a contact centre.** Let the agent absorb the first thirty seconds of every call and pass on only what needs an operator, so the human queue sees fewer, better calls.
- **Voice-driven directory.** Callers say a person or team name instead of navigating a menu tree; the agent maps the name to a number and connects them.
- **Deflection with a safety valve.** The agent answers routine questions itself and transfers out only when it cannot help, which is the single most effective way to keep an automated line from trapping people.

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
| `LICENSE` | MIT licence text. |

Inside `agent.py` the moving parts are small and worth naming individually:

| Component | Purpose |
|-----------|---------|
| `DEPARTMENTS` | Module-level dict mapping `sales` / `billing` / `support` to E.164 numbers read from `TRANSFER_*` environment variables, each with a hardcoded fallback default. |
| `_resolve_transfer_uri(destination)` | Turns a department name or raw number into a SIP URI. Strips `tel:` / `sip:` prefixes, passes through anything already containing `@`, appends `VOBIZ_SIP_DOMAIN` when set, and otherwise falls back to a bare `tel:` URI. |
| `TransferTools` | An `llm.ToolContext` holding the call's `JobContext` and the dialled number, so the tool can identify the participant to transfer. |
| `TransferTools.transfer_call` | The single `@llm.function_tool`. Resolves the URI, finds the SIP participant, issues the transfer, and returns a plain-language success or failure string back to the model. |
| `TransferTools._find_sip_participant` | Returns `sip_<phone_number>` on the outbound path, or the first remote participant's identity on the inbound path. |
| `CallTransferAgent` | System instructions (departments, confirm-once-then-transfer, keep it short) plus the `on_enter()` greeting. |
| `entrypoint(ctx)` | Parses dispatch metadata, builds the `AgentSession` with Deepgram `nova-3` STT, OpenAI `gpt-4o-mini` LLM, OpenAI `tts-1` TTS, Silero VAD and telephony noise cancellation, then dials if a number was supplied. |

## Prerequisites

| Requirement | Notes |
|-------------|-------|
| Python 3.10 or newer | `livekit-agents` 1.5 requires 3.10+, and `agent.py` uses builtin generic annotations (`dict[str, str]`). 3.11 is a good choice. |
| A [LiveKit Cloud](https://cloud.livekit.io) project | Provides `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`. |
| A [Vobiz](https://vobiz.ai) account with a SIP trunk | You need the SIP domain for your trunk and at least one number to dial from. See [SIP trunking on docs.vobiz.ai](https://docs.vobiz.ai/platform/sip/overview). |
| A LiveKit **outbound** SIP trunk pointing at Vobiz | Its ID (`ST_…`) becomes `OUTBOUND_TRUNK_ID`. See [outbound trunks](https://docs.vobiz.ai/platform/sip/outbound-trunks) and the [Vobiz + LiveKit integration guide](https://docs.vobiz.ai/integrations/livekit). |
| An OpenAI API key | Used for both the LLM (`gpt-4o-mini`) and TTS (`tts-1`). |
| A Deepgram API key | Used for STT (`nova-3`, multilingual). |
| Destination numbers you control | For a first test, point at least one `TRANSFER_*` variable at a phone you can answer. |

No tunnel is required. The worker connects outbound to LiveKit over WebSocket and receives its jobs on that connection, so there is nothing to expose publicly and no `ngrok` step.

## Setup

1. **Clone the repository and enter it.**

   ```bash
   git clone https://github.com/vobiz-ai/Vobiz-Livekit-Call-Transfer-Example.git
   cd Vobiz-Livekit-Call-Transfer-Example
   ```

2. **Create a virtual environment and install the dependencies.**

   ```bash
   python3 -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install --upgrade pip
   pip install -r requirements.txt
   ```

3. **Create your `.env` from the template.**

   ```bash
   cp .env.example .env
   ```

4. **Fill in the credentials.** Open `.env` and set the LiveKit, OpenAI, and Deepgram keys. Both `agent.py` and `make_call.py` call `load_dotenv(".env")` with a relative path, so `.env` must live in this directory and you must run the commands from here.

5. **Point the agent at your Vobiz trunk.** Set `VOBIZ_SIP_DOMAIN` to your trunk's SIP domain (for example `xxxx.sip.vobiz.ai`) and `OUTBOUND_TRUNK_ID` to the LiveKit outbound trunk ID that terminates on Vobiz.

6. **Set your transfer destinations.** Replace the placeholder values of `TRANSFER_SALES`, `TRANSFER_BILLING`, and `TRANSFER_SUPPORT` with real E.164 numbers. Start with one number you can answer yourself so the first transfer is easy to verify.

7. **Download the Silero VAD weights (optional but recommended).**

   ```bash
   python agent.py download-files
   ```

   This pre-fetches the model files so the first call does not stall while they download.

## Configuration

Every variable below is read by the code in this repository. Nothing else is consulted.

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `LIVEKIT_URL` | Yes | — | LiveKit project WebSocket URL, e.g. `wss://your-project.livekit.cloud`. Read by the agents CLI and explicitly checked by `make_call.py`. |
| `LIVEKIT_API_KEY` | Yes | — | LiveKit API key. Same consumers as above. |
| `LIVEKIT_API_SECRET` | Yes | — | LiveKit API secret. Same consumers as above. |
| `OPENAI_API_KEY` | Yes | — | Used by `openai.LLM(model="gpt-4o-mini")` and `openai.TTS(model="tts-1", voice="alloy")`. |
| `DEEPGRAM_API_KEY` | Yes | — | Used by `deepgram.STT(model="nova-3", language="multi")`. |
| `OUTBOUND_TRUNK_ID` | For outbound calls | `None` | LiveKit outbound SIP trunk ID (`ST_…`) passed as `sip_trunk_id` to `CreateSIPParticipantRequest`. Not needed if you only take inbound calls. |
| `VOBIZ_SIP_DOMAIN` | Strongly recommended | `""` (empty string) | SIP domain appended to the transfer target, producing `sip:+1XXXXXXXXXX@<domain>`. When empty, `_resolve_transfer_uri()` falls back to a bare `tel:` URI and the trunk must resolve the destination itself. |
| `TRANSFER_SALES` | No | `+15550001111` | E.164 number the `sales` department resolves to. |
| `TRANSFER_BILLING` | No | `+15550002222` | E.164 number the `billing` department resolves to. |
| `TRANSFER_SUPPORT` | No | `+15550003333` | E.164 number the `support` department resolves to. This is also the destination the LLM tool falls back to, because `transfer_call` declares `destination: str = "support"`. |

The defaults for the three `TRANSFER_*` variables are hardcoded in `agent.py`, so the agent will start and transfer even with none of them set — straight to placeholder numbers that go nowhere. Set them before your first real test.

`.env.example` also ships a `DEFAULT_TRANSFER_NUMBER` entry. No code in this repository reads it; it is there as a convenient place to record your own catch-all destination if you extend the agent. Leaving it set has no effect.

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

Three behaviours are easy to miss:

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

## Troubleshooting

| Symptom | Likely cause | Fix |
|---------|--------------|-----|
| Tool returns `Transfer failed: could not identify the remote SIP participant.` | `_find_sip_participant()` found neither a dialled `phone_number` nor any entry in `room.remote_participants` — usually the caller has not joined the room yet, or you are running in `console` mode where there is no SIP leg. | Trigger the transfer only after the call is connected. On the outbound path, confirm the dispatch metadata actually carried `phone_number`, since the identity is reconstructed as `sip_<number>`. |
| `make_call.py` prints `ERROR: Missing LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET in .env` | `load_dotenv(".env")` resolves relative to the current working directory, so the file was not found. | Run the script from the repository directory, and confirm `.env` exists there (`cp .env.example .env`). |
| `make_call.py` prints `ERROR: Phone number must start with + (E.164 format)` | The `--to` value failed the `startswith("+")` check. | Pass the full international form, e.g. `--to +15550008888`. |
| Outbound call never dials; worker logs the room and then stops | `OUTBOUND_TRUNK_ID` is unset, so `None` is sent as `sip_trunk_id` to `CreateSIPParticipantRequest`. | Set `OUTBOUND_TRUNK_ID` in `.env` to the LiveKit outbound trunk ID that terminates on Vobiz. |
| Dispatch succeeds but no worker takes the job | The dispatched agent name and the registered worker name differ. `make_call.py` uses the `AGENT_NAME` constant; `agent.py` uses `WorkerOptions(agent_name=...)`. | Keep both set to `call-transfer-agent`, or change them together. Also confirm Terminal 1 logged `registered worker`. |
| Transfer is issued but the caller is dropped instead of connected | The `transfer_to` URI is not routable by the trunk — commonly `VOBIZ_SIP_DOMAIN` is empty, so a bare `tel:` URI was emitted, or the destination is not permitted on the trunk. | Set `VOBIZ_SIP_DOMAIN` to your Vobiz trunk domain and check the resolved URI in the `Initiating transfer to … → …` log line. |
| Caller says "put me through to the billing team" and the agent transfers to support | `DEPARTMENTS` is matched exactly after `.lower()`, so a phrase is not a key; the tool's default `"support"` then applies. | Rely on the system instructions to normalise to a single word, or extend `_resolve_transfer_uri()` with fuzzy or alias matching. |
| `TypeError` on `dict[str, str]`, or plugin import errors on start | Running under Python 3.9 or older, or dependencies installed outside the active virtualenv. | Use Python 3.10+ and reinstall with `pip install -r requirements.txt` inside the activated `.venv`. |
| Long pause on the first call before the agent speaks | Silero VAD weights are being downloaded on demand. | Run `python agent.py download-files` once before serving traffic. |

## Security notes

- **`.env` is gitignored — keep it that way.** It carries LiveKit, OpenAI, Deepgram, and trunk credentials. Commit `.env.example` only.
- **`transfer_call` will dial whatever the caller asks for.** The tool accepts any E.164 string, and anything that is not a known department name is passed through as a literal destination. On a line reachable from the PSTN, that is a route to expensive destinations. Before exposing this publicly, restrict the tool to `DEPARTMENTS` keys, or validate the number against an allow-list of countries or prefixes.
- **Transcripts leave your infrastructure.** Caller audio goes to Deepgram for transcription and the conversation text goes to OpenAI. Check that this matches your data-handling obligations, and use regional endpoints or self-hosted models where it does not.
- **After a cold transfer, the caller is beyond your logging.** Once the REFER is accepted, the conversation continues without the agent, so nothing after that point appears in your agent logs. Record what you need — destination, timestamp, participant identity — before the transfer is issued.
- **Restrict the trunk at the edge.** Apply IP access control lists and credential authentication on the Vobiz side so that only your LiveKit project can originate through the trunk. See [SIP credentials](https://docs.vobiz.ai/platform/sip/credentials) and [IP access control lists](https://docs.vobiz.ai/platform/sip/ip-access-control-list).
- **Log lines contain phone numbers.** `Dialing %s` and the transfer log both emit E.164 numbers at INFO level. Treat the worker's logs as personal data and set retention accordingly.

## Roadmap

> Planned improvements to this example. Ideas and pull requests are welcome —
> open an issue to discuss anything here.

- [ ] **Warm (attended) transfer variant.** Add a second entrypoint that dials the destination on a separate leg, lets the agent brief the human, and only then bridges the caller — alongside the cold path rather than replacing it.
- [ ] **Transfer-failure fallback.** `transfer_call()` currently returns a failure string to the model and stops there. Add a retry against a secondary destination, and a graceful spoken fallback ("I could not reach billing — may I take a message?") when the REFER is rejected.
- [ ] **Load departments from configuration.** Replace the hardcoded `DEPARTMENTS` dict with a JSON or YAML directory file, so adding a team is a config change rather than a code edit, with aliases and per-department opening hours.
- [ ] **Destination allow-listing.** Add prefix and country validation in `_resolve_transfer_uri()` so caller-supplied numbers are checked before a REFER is issued.
- [ ] **Post-transfer analytics.** Emit a structured event on every transfer — destination, resolved URI, participant identity, latency from request to REFER — and correlate it with the Vobiz call record for a per-department success rate.
- [ ] **Tests.** There is no test suite yet. `_resolve_transfer_uri()` is pure and easy to cover; the tool path can be exercised with a mocked `ctx.api.sip`.
- [ ] **Configurable ringback.** Expose `play_dialtone` as an environment variable instead of an in-code constant, so the caller experience can be tuned without editing `agent.py`.

## Contributing

Issues and pull requests are welcome. If you hit something that does not work as documented here, please open an issue with your Python version, the relevant worker log lines, and the resolved transfer URI (with the destination number masked).

Before opening a pull request:

```bash
source .venv/bin/activate
pip install -r requirements.txt
python -m compileall agent.py make_call.py    # syntax check
python agent.py console                       # smoke-test the conversation locally
```

Please keep changes scoped to one concern, avoid committing anything from `.env`, and mask any real phone numbers in examples and log excerpts.

## References

- [LiveKit — cold transfer](https://docs.livekit.io/telephony/features/transfers/cold/)
- [LiveKit — Python API reference](https://docs.livekit.io/reference/python/livekit/api/)
- [Vobiz + LiveKit integration guide](https://docs.vobiz.ai/integrations/livekit)
- [Vobiz SIP trunking overview](https://docs.vobiz.ai/platform/sip/overview)
- [Vobiz outbound trunks](https://docs.vobiz.ai/platform/sip/outbound-trunks)

## License

Released under the [MIT License](./LICENSE) © Vobiz.

MIT is permissive: you may use, modify, and redistribute this code, including in
closed-source commercial products, provided the copyright notice and licence text
are retained. There is no warranty. If your organisation needs a different
licensing arrangement, contact [piyush@vobiz.ai](mailto:piyush@vobiz.ai).

## Built by Team Vobiz

[Vobiz](https://vobiz.ai) is a programmable voice and SIP-trunking platform for
voice APIs, SIP trunking, and AI voice agents. This repository is built and
maintained by the Vobiz team.

**Maintainer:** Piyush Sahoo — [piyush@vobiz.ai](mailto:piyush@vobiz.ai) · [LinkedIn](https://www.linkedin.com/in/piyush-s713/)

Questions, or want to talk through an integration? Open an issue on this repo,
or reach out directly at [piyush@vobiz.ai](mailto:piyush@vobiz.ai).

**Useful links:** [Docs](https://docs.vobiz.ai) · [API reference](https://docs.vobiz.ai/api-reference) · [Sign up](https://vobiz.ai)
