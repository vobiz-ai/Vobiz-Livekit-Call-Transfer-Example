# Vobiz + LiveKit — Call Transfer Agent (SIP REFER)

Demonstrates **SIP cold-transfer (SIP REFER)** using LiveKit Agents + Vobiz SIP trunk.

The agent answers an outbound or inbound call, greets the caller, and can transfer them to a named department (Sales, Billing, Support) or any raw E.164 number via a single LLM tool call.

---

## What It Does

```
Caller picks up
      ↓
Agent greets: "Welcome to Vobiz. How can I help?"
      ↓
Caller: "Transfer me to billing"
      ↓
Agent calls transfer_call("billing")
      ↓
LiveKit sends SIP REFER to Vobiz trunk
      ↓
Vobiz cold-transfers the call to +15550002222
      ↓
Agent session ends
```

---

## Key Concepts

| Concept | API / Class |
|---------|-------------|
| SIP cold-transfer | `api.TransferSIPParticipantRequest` |
| Transfer URI format | `sip:+<E.164>@<domain>` |
| Agent tool | `@llm.function_tool` on `TransferTools` |
| Outbound dialing | `api.CreateSIPParticipantRequest` |

---

## Environment Variables

Create a `.env` file in this folder (or copy from the root `.env`):

```bash
# LiveKit Cloud
LIVEKIT_URL=wss://your-project.livekit.cloud
LIVEKIT_API_KEY=APIxxxxxxxxxx
LIVEKIT_API_SECRET=xxxxxxxxxxxxxxxxxxxxxxxxxx

# OpenAI
OPENAI_API_KEY=sk-xxxx

# Deepgram
DEEPGRAM_API_KEY=xxxx

# Vobiz SIP
VOBIZ_SIP_DOMAIN=xxxx.sip.vobiz.ai
OUTBOUND_TRUNK_ID=ST_xxxxxxxxxxxx

# Transfer destinations (E.164 phone numbers)
TRANSFER_SALES=+15550001111
TRANSFER_BILLING=+15550002222
TRANSFER_SUPPORT=+15550003333
```

---

## Setup

```bash
# From the repo root — activate the shared venv
source ".venv/bin/activate"

# Or create a local one
python3.11 -m venv .venv && source .venv/bin/activate
pip install livekit-agents livekit-plugins-openai livekit-plugins-deepgram \
            livekit-plugins-silero livekit-plugins-noise-cancellation python-dotenv
```

---

## Running

### Step 1 — Start the agent worker

```bash
cd 01-call-transfer-agent
python agent.py start
```

You should see:
```
INFO  registered worker  agent_name=call-transfer-agent  region=India South
```

### Step 2 — Place an outbound call

```bash
# From repo root
python make_call.py --to +91XXXXXXXXXX --agent call-transfer-agent
```

### Step 3 — Test the transfer

When the agent picks up, say:
- **"Transfer me to sales"**
- **"Connect me to billing"**
- **"Can I speak to support please"**
- **"Transfer to +15550003333"** (raw number also works)

---

## How the Transfer Works

```python
# agent.py — the transfer tool
@llm.function_tool(description="Transfer to a department or phone number")
async def transfer_call(self, destination: str = "support") -> str:
    transfer_uri = _resolve_transfer_uri(destination)
    # → "sip:+15550002222@xxxx.sip.vobiz.ai"

    await self._ctx.api.sip.transfer_sip_participant(
        api.TransferSIPParticipantRequest(
            room_name=self._ctx.room.name,
            participant_identity=participant_identity,
            transfer_to=transfer_uri,
            play_dialtone=False,   # set True to play ringback
        )
    )
```

### URI resolution

```
"sales"          →  TRANSFER_SALES env var  →  sip:+15550001111@xxxx.sip.vobiz.ai
"billing"        →  TRANSFER_BILLING        →  sip:+15550002222@xxxx.sip.vobiz.ai
"+15550003333"  →  raw number              →  sip:+15550003333@xxxx.sip.vobiz.ai
```

---

## Customising

**Add a new department:**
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

**Play dialtone to caller during transfer:**
```python
play_dialtone=True   # caller hears ringback while transferring
```

---

## Expected Logs

```
INFO  Dialing +91XXXXXXXXXX…
INFO  Call answered.
INFO  Initiating transfer to billing → sip:+15550002222@xxxx.sip.vobiz.ai
```

---

## Docs

- [LiveKit SIP Transfers](https://docs.livekit.io/telephony/features/transfers/cold/)
- [TransferSIPParticipantRequest](https://docs.livekit.io/reference/python/livekit/api/)
- [Vobiz SIP setup](https://vobiz.ai/docs)

---

## Built by Team Vobiz

[Vobiz](https://vobiz.ai) is a programmable voice & SIP-trunking platform for
voice APIs, SIP trunking, and AI voice agents. This repository is built and
maintained by the Vobiz team.

**Maintainer:** Piyush Sahoo — [piyush@vobiz.ai](mailto:piyush@vobiz.ai) · [LinkedIn](https://www.linkedin.com/in/piyush-s713/)

Questions, or want to talk through an integration? Open an issue on this repo,
or reach out directly at [piyush@vobiz.ai](mailto:piyush@vobiz.ai).

**Useful links:** [Docs](https://docs.vobiz.ai) · [API reference](https://docs.vobiz.ai/api-reference) · [Sign up](https://vobiz.ai)

## License

[MIT](./LICENSE) © Vobiz
