"""
01 - Call Transfer Agent
========================
Demonstrates SIP cold-transfer (SIP REFER) via Vobiz.

Flow:
  1. Agent answers an outbound (or inbound) call.
  2. Caller can ask to be transferred to sales, billing, or a specific number.
  3. Agent uses transfer_call() tool to perform a SIP REFER to the Vobiz trunk.
  4. LiveKit emits the REFER; Vobiz routes it to the destination PSTN number.

Key LiveKit API:  api.TransferSIPParticipantRequest
Docs:             https://docs.livekit.io/telephony/features/transfers/cold/
Wavix pattern:    sip:+<E.164>@<country>.wavix.net
"""

import asyncio
import json
import logging
import os
from typing import Optional

from dotenv import load_dotenv
from livekit import agents, api
from livekit.agents import Agent, AgentSession, RoomInputOptions, llm
from livekit.plugins import deepgram, noise_cancellation, openai, silero

load_dotenv(".env")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("call-transfer-agent")

OUTBOUND_TRUNK_ID = os.getenv("OUTBOUND_TRUNK_ID")
SIP_DOMAIN = os.getenv("VOBIZ_SIP_DOMAIN", "")

# Destination map — fill these in with real E.164 numbers
DEPARTMENTS: dict[str, str] = {
    "sales":   os.getenv("TRANSFER_SALES",   "+15550001111"),
    "billing": os.getenv("TRANSFER_BILLING", "+15550002222"),
    "support": os.getenv("TRANSFER_SUPPORT", "+15550003333"),
}


# ---------------------------------------------------------------------------
# Helper: build a SIP URI from a phone number / department name
# ---------------------------------------------------------------------------

def _resolve_transfer_uri(destination: str) -> str:
    """
    Accept a department name (sales/billing/support) or a raw E.164 number
    and return a fully-qualified SIP URI for Vobiz.

    Format expected by Vobiz / Wavix:
        sip:+19495550100@us.wavix.net
    or any configured SIP domain:
        sip:+19495550100@<VOBIZ_SIP_DOMAIN>
    """
    # Resolve department alias
    resolved = DEPARTMENTS.get(destination.lower(), destination)

    # Strip any existing scheme prefixes
    clean = resolved.replace("tel:", "").replace("sip:", "").strip()

    if "@" in clean:
        return f"sip:{clean}"

    if SIP_DOMAIN:
        return f"sip:{clean}@{SIP_DOMAIN}"

    # Fallback: tel URI (works for Twilio-style trunks)
    return f"tel:{clean}"


# ---------------------------------------------------------------------------
# Tools
# ---------------------------------------------------------------------------

class TransferTools(llm.ToolContext):
    """LLM-callable tools for this agent."""

    def __init__(self, ctx: agents.JobContext, phone_number: Optional[str] = None):
        super().__init__(tools=[])
        self._ctx = ctx
        self._phone_number = phone_number

    @llm.function_tool(
        description=(
            "Transfer the active call to a department (sales, billing, support) "
            "or to a specific phone number in E.164 format (+1XXXXXXXXXX). "
            "Call this immediately when the user requests a transfer."
        )
    )
    async def transfer_call(self, destination: str = "support") -> str:
        """
        Args:
            destination: Department name OR E.164 phone number.
        """
        transfer_uri = _resolve_transfer_uri(destination)
        logger.info("Initiating transfer to %s  →  %s", destination, transfer_uri)

        # Identify the SIP participant to transfer
        participant_identity = self._find_sip_participant()
        if not participant_identity:
            return "Transfer failed: could not identify the remote SIP participant."

        try:
            await self._ctx.api.sip.transfer_sip_participant(
                api.TransferSIPParticipantRequest(
                    room_name=self._ctx.room.name,
                    participant_identity=participant_identity,
                    transfer_to=transfer_uri,
                    play_dialtone=False,  # set True to play ringback to caller
                )
            )
            return f"Transfer to {destination} initiated successfully."
        except Exception as exc:
            logger.error("Transfer failed: %s", exc)
            return f"Transfer failed: {exc}"

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _find_sip_participant(self) -> Optional[str]:
        """Return the identity of the SIP participant in the room."""
        if self._phone_number:
            return f"sip_{self._phone_number}"

        for participant in self._ctx.room.remote_participants.values():
            return participant.identity

        return None


# ---------------------------------------------------------------------------
# Agent definition
# ---------------------------------------------------------------------------

class CallTransferAgent(Agent):
    """
    Answers the call, introduces itself, and can transfer to departments
    or specific numbers upon request.
    """

    def __init__(self) -> None:
        super().__init__(
            instructions="""
            You are a professional AI receptionist for Vobiz.

            Available departments you can transfer to:
            - Sales   (ask for sales team or new accounts)
            - Billing (ask for billing questions or invoices)
            - Support (ask for technical help)

            Rules:
            1. Greet the caller warmly and ask how you can help.
            2. When the caller asks to be transferred, confirm the destination once,
               then IMMEDIATELY call transfer_call() without asking again.
            3. If the caller gives a specific phone number, pass it directly to transfer_call().
            4. Keep responses short — this is a phone call.
            5. Do NOT make up information about accounts or orders.
            """
        )

    async def on_enter(self) -> None:
        await self.session.generate_reply(
            instructions="Greet the caller and offer to connect them to the right department."
        )


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

async def entrypoint(ctx: agents.JobContext):
    logger.info("Room: %s", ctx.room.name)

    # Parse phone number from dispatch metadata
    phone_number: Optional[str] = None
    try:
        if ctx.job.metadata:
            phone_number = json.loads(ctx.job.metadata).get("phone_number")
    except Exception:
        logger.warning("No phone_number in metadata — treating as inbound call.")

    tools = TransferTools(ctx, phone_number)

    session = AgentSession(
        stt=deepgram.STT(model="nova-3", language="multi"),
        llm=openai.LLM(model="gpt-4o-mini"),
        tts=openai.TTS(model="tts-1", voice="alloy"),
        vad=silero.VAD.load(),
        tools=tools.flatten(),
    )

    await session.start(
        room=ctx.room,
        agent=CallTransferAgent(),
        room_input_options=RoomInputOptions(
            noise_cancellation=noise_cancellation.BVCTelephony(),
        ),
    )

    # Place the outbound call if we have a phone number
    if phone_number:
        logger.info("Dialing %s …", phone_number)
        await ctx.api.sip.create_sip_participant(
            api.CreateSIPParticipantRequest(
                room_name=ctx.room.name,
                sip_trunk_id=OUTBOUND_TRUNK_ID,
                sip_call_to=phone_number,
                participant_identity=f"sip_{phone_number}",
                wait_until_answered=True,
            )
        )
        logger.info("Call answered.")
    else:
        # Inbound path — on_enter() handles the greeting
        logger.info("Inbound call — agent greeting will fire via on_enter().")


if __name__ == "__main__":
    agents.cli.run_app(
        agents.WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name="call-transfer-agent",
        )
    )
