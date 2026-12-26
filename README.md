# LiveKit call transfer: send callers to staff

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://www.python.org/)
[![Vobiz docs](https://img.shields.io/badge/Vobiz-docs-E83C00.svg)](https://www.vobiz.ai/docs/examples/vobiz-livekit-call-transfer-example)

Transfer a live call from a LiveKit AI agent to a person: the agent works out where the caller needs to go, then hands the call to that number with a SIP REFER.

**Built with:** Python, LiveKit Agents, a Vobiz SIP trunk, OpenAI `gpt-4o-mini` and `tts-1`, Deepgram `nova-3`

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./assets/how-it-works-dark.svg">
  <img src="./assets/how-it-works-light.svg" alt="The LiveKit agent asks LiveKit to transfer the call, LiveKit sends a SIP REFER to Vobiz, and Vobiz connects the caller to the destination number.">
</picture>

1. The caller asks the agent for a department, such as billing, or for a phone number.
2. The phone network carries it to Vobiz.
3. The model calls the `transfer_call` tool, which maps the department to its number and builds `sip:<number>@<VOBIZ_SIP_DOMAIN>`.
4. The agent sends a `TransferSIPParticipantRequest`, and LiveKit sends a SIP REFER on the Vobiz trunk.
5. Vobiz connects the caller to the destination. The agent and LiveKit drop out of the call: this is a cold transfer.
6. The phone network rings the phone.

The tool matches department names exactly, after lowercasing. A request with no clear destination goes to support. The caller hears silence during the transfer: set `play_dialtone=True` to play ringback instead.

## Before you start

- Python 3.10 or newer.
- A [LiveKit Cloud](https://cloud.livekit.io) project, or a self-hosted LiveKit server.
- A Vobiz outbound SIP trunk, and a LiveKit outbound trunk (`ST_…`) that points at it. See [LiveKit and Vobiz: real-time AI calls on SIP](https://www.vobiz.ai/docs/integrations/livekit).
- An OpenAI API key and a Deepgram API key.
- A phone you can answer, to use as a transfer destination.

No tunnel or public URL is needed: the worker connects out to LiveKit.

## Run it

### 1. Clone the repo

```bash
git clone https://github.com/vobiz-ai/Vobiz-Livekit-Call-Transfer-Example.git
cd Vobiz-Livekit-Call-Transfer-Example
```

### 2. Install the dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python agent.py download-files
```

The last command downloads the Silero VAD model, so the first call isn't delayed.

### 3. Configure

```bash
cp .env.example .env
```

Fill in `.env` with the variables under [Configuration](#configuration). Point at least one `TRANSFER_*` number at a phone you can answer. Run every command from the repo folder: the scripts load `.env` from the current directory.

### 4. Start the agent worker

```bash
python agent.py start
```

The worker registers with LiveKit as `call-transfer-agent`. Leave it running.

### 5. Place a call

In a second terminal, in the same folder:

```bash
python make_call.py --to +91XXXXXXXXXX
```

The number must be in E.164 format, starting with `+`. For inbound calls, route a Vobiz number to a LiveKit inbound trunk with a dispatch rule for `call-transfer-agent` instead.

### 6. Test it

Answer the call, then say "Transfer me to billing", "Connect me to sales" or "Transfer to +91XXXXXXXXXX". The agent confirms the destination once, then your call rings through to that number.

## Configuration

| Variable | Required | Default | Description |
|---|---|---|---|
| `LIVEKIT_URL` | Yes | None | LiveKit project URL, such as `wss://your-project.livekit.cloud`. |
| `LIVEKIT_API_KEY` | Yes | None | LiveKit API key. |
| `LIVEKIT_API_SECRET` | Yes | None | LiveKit API secret. |
| `OPENAI_API_KEY` | Yes | None | Used for the LLM (`gpt-4o-mini`) and speech (`tts-1`). |
| `DEEPGRAM_API_KEY` | Yes | None | Used for speech-to-text (`nova-3`). |
| `OUTBOUND_TRUNK_ID` | For outbound calls | None | The LiveKit outbound trunk ID (`ST_…`) that points at your Vobiz trunk. |
| `VOBIZ_SIP_DOMAIN` | For transfers | Empty | Your Vobiz SIP domain, such as `xxxx.sip.vobiz.ai`. Transfers go to `sip:<number>@<domain>`; left empty, the agent falls back to a `tel:` URI, which your trunk may not accept. |
| `TRANSFER_SALES` | No | `+15550001111` | Where a sales transfer goes. The default is a placeholder: replace it. |
| `TRANSFER_BILLING` | No | `+15550002222` | Where a billing transfer goes. |
| `TRANSFER_SUPPORT` | No | `+15550003333` | Where a support transfer goes, and the default when no department is named. |

## Key code

The transfer itself is one LiveKit API call:

```python
await self._ctx.api.sip.transfer_sip_participant(
    api.TransferSIPParticipantRequest(
        room_name=self._ctx.room.name,
        participant_identity=participant_identity,
        transfer_to=transfer_uri,  # sip:<number>@<VOBIZ_SIP_DOMAIN>
        play_dialtone=False,       # set True to play ringback to the caller
    )
)
```

## Troubleshooting

| Problem | Likely cause | Fix |
|---------|--------------|-----|
| Tool returns `Transfer failed: could not identify the remote SIP participant.` | `_find_sip_participant()` found neither a dialed `phone_number` nor any entry in `room.remote_participants` — usually the caller has not joined the room yet, or you are running in `console` mode where there is no SIP leg. | Trigger the transfer only after the call is connected. On the outbound path, confirm the dispatch metadata actually carried `phone_number`, since the identity is reconstructed as `sip_<number>`. |
| `make_call.py` prints `ERROR: Missing LIVEKIT_URL / LIVEKIT_API_KEY / LIVEKIT_API_SECRET in .env` | `load_dotenv(".env")` resolves relative to the current working directory, so the file was not found. | Run the script from the repository directory, and confirm `.env` exists there (`cp .env.example .env`). |
| `make_call.py` prints `ERROR: Phone number must start with + (E.164 format)` | The `--to` value failed the `startswith("+")` check. | Pass the full international form, e.g. `--to +15550008888`. |
| Outbound call never dials; worker logs the room and then stops | `OUTBOUND_TRUNK_ID` is unset, so `None` is sent as `sip_trunk_id` to `CreateSIPParticipantRequest`. | Set `OUTBOUND_TRUNK_ID` in `.env` to the LiveKit outbound trunk ID that terminates on Vobiz. |
| Dispatch succeeds but no worker takes the job | The dispatched agent name and the registered worker name differ. `make_call.py` uses the `AGENT_NAME` constant; `agent.py` uses `WorkerOptions(agent_name=...)`. | Keep both set to `call-transfer-agent`, or change them together. Also confirm Terminal 1 logged `registered worker`. |
| Transfer is issued but the caller is dropped instead of connected | The `transfer_to` URI is not routable by the trunk — commonly `VOBIZ_SIP_DOMAIN` is empty, so a bare `tel:` URI was emitted, or the destination is not permitted on the trunk. | Set `VOBIZ_SIP_DOMAIN` to your Vobiz trunk domain and check the resolved URI in the `Initiating transfer to … → …` log line. |
| Caller says "put me through to the billing team" and the agent transfers to support | `DEPARTMENTS` is matched exactly after `.lower()`, so a phrase is not a key; the tool's default `"support"` then applies. | Rely on the system instructions to normalise to a single word, or extend `_resolve_transfer_uri()` with fuzzy or alias matching. |
| `TypeError` on `dict[str, str]`, or plugin import errors on start | Running under Python 3.9 or older, or dependencies installed outside the active virtualenv. | Use Python 3.10+ and reinstall with `pip install -r requirements.txt` inside the activated `.venv`. |
| Long pause on the first call before the agent speaks | Silero VAD weights are being downloaded on demand. | Run `python agent.py download-files` once before serving traffic. |

## Before you go to production

- **`.env` is gitignored — keep it that way.** It carries LiveKit, OpenAI, Deepgram, and trunk credentials. Commit `.env.example` only.
- **`transfer_call` will dial whatever the caller asks for.** The tool accepts any E.164 string, and anything that is not a known department name is passed through as a literal destination. On a line reachable from the PSTN, that is a route to expensive destinations. Before exposing this publicly, restrict the tool to `DEPARTMENTS` keys, or validate the number against an allow-list of countries or prefixes.
- **Transcripts leave your infrastructure.** Caller audio goes to Deepgram for transcription and the conversation text goes to OpenAI. Check that this matches your data-handling obligations, and use regional endpoints or self-hosted models where it does not.
- **After a cold transfer, the caller is beyond your logging.** Once the REFER is accepted, the conversation continues without the agent, so nothing after that point appears in your agent logs. Record what you need — destination, timestamp, participant identity — before the transfer is issued.
- **Restrict the trunk at the edge.** Apply IP access control lists and credential authentication on the Vobiz side so that only your LiveKit project can originate through the trunk. See [SIP credentials](https://www.vobiz.ai/docs/platform/sip/credentials) and [IP access control lists](https://www.vobiz.ai/docs/platform/sip/ip-access-control-list).
- **Log lines contain phone numbers.** `Dialing %s` and the transfer log both emit E.164 numbers at INFO level. Treat the worker's logs as personal data and set retention accordingly.

## Learn more

- [Docs page for this example](https://www.vobiz.ai/docs/examples/vobiz-livekit-call-transfer-example)
- [Reference](./REFERENCE.md): the full call flow, file layout, endpoints and customization notes
- [LiveKit agent-to-agent handoff on a live call](https://github.com/vobiz-ai/Vobiz-Livekit-Agent-to-Agent-Handoff-Example): pass the call to another AI agent instead of a person.
- [LiveKit all-in-one voice agent for Vobiz](https://github.com/vobiz-ai/Livekit-Vobiz-All-feature-Example): transfers, handoffs, DTMF and AMD in one agent.
- [LiveKit outbound voice agent over Vobiz SIP](https://github.com/vobiz-ai/LiveKit-Vobiz-Outbound): start with a plain outbound agent.
- [LiveKit and Vobiz: real-time AI calls on SIP](https://www.vobiz.ai/docs/integrations/livekit): set up the Vobiz and LiveKit trunks.

## Support

- **A problem with this example:** [open an issue](https://github.com/vobiz-ai/Vobiz-Livekit-Call-Transfer-Example/issues).
- **Your account, your numbers or a live call:** in the [Vobiz Console](https://console.vobiz.ai), click **Support** > **Submit a Ticket**. Include the call UUID and the time of the call. Never share your Auth Token.
- **Platform status:** [status.vobiz.ai](https://status.vobiz.ai)

## License

[MIT](./LICENSE) © Vobiz

**Maintainer:** Piyush Sahoo · [LinkedIn](https://www.linkedin.com/in/piyush-s713/)
