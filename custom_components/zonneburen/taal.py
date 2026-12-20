"""Het energieplan in gewone taal, en vragen over het plan, via Zonneburen.

Het taalmodel draait op de server van de wijk, niet in Home Assistant: daar staat de sleutel, daar zet het bestuur het
aan of uit, en daar geldt de grens van 20 vragen per huis per dag. Het model krijgt alleen de cijfers van het plan,
nooit een naam of adres. De bewoner kiest zelf of hij het wil (de schakelaar "Uitleg in gewone taal").

Vraag op huis/<adres>/hub/taal, antwoord op huis/<adres>/hub/taalantwoord (zelfde id).
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time

TIMEOUT_S = 90               # een vraag aan het taalmodel duurt soms een halve minuut
UITLEG_ELKE_S = 60 * 60      # de uitleg vanzelf hooguit eens per uur (de server houdt dat ook bij)
GESPREK = 6                  # zoveel beurten gaan mee als context
MAX_STAAT = 255              # een toestand in Home Assistant is hooguit 255 tekens


def kort(tekst: str | None) -> str | None:
    if tekst is None:
        return None
    return tekst if len(tekst) <= MAX_STAAT else tekst[: MAX_STAAT - 1].rstrip() + "…"


class TaalFout(Exception):
    """Geen antwoord: met de reden in gewone taal."""


class Taalmodel:
    def __init__(self, hub) -> None:
        self.hub = hub
        self.aan: bool | None = None          # None = nog niet bekend (geen verbinding)
        self.wijk_reden: str | None = None    # waarom de wijk het (nog) niet aanbiedt
        self.uitleg: str | None = None
        self.vast: str | None = None          # de vaste zin uit de cijfers, altijd beschikbaar
        self.uitleg_reden: str | None = None
        self.uitleg_op: float | None = None
        self.vraag: str | None = None
        self.antwoord: str | None = None
        self.antwoord_reden: str | None = None
        self.antwoord_op: float | None = None
        self.over: int | None = None
        self.gesprek: list[dict] = []
        self.bezig = False
        self._open: dict[str, asyncio.Future] = {}
        self._uitleg_gevraagd = 0.0

    # ------------------------------------------------------------------ Berichten

    async def _verzoek(self, soort: str, **velden) -> dict:
        if not self.hub.verbinding.verbonden:
            raise TaalFout("Geen verbinding met Zonneburen.")
        verzoek_id = secrets.token_hex(6)
        toekomst = self.hub.hass.loop.create_future()
        self._open[verzoek_id] = toekomst
        self.hub._publiceer_huis("hub/taal", json.dumps({"id": verzoek_id, "soort": soort, **velden}, ensure_ascii=False), qos=1)
        try:
            antwoord = await asyncio.wait_for(toekomst, TIMEOUT_S)
        except TimeoutError as fout:
            raise TaalFout("Zonneburen gaf geen antwoord. Probeer het zo nog eens.") from fout
        finally:
            self._open.pop(verzoek_id, None)
        self._werk_bij(antwoord)
        return antwoord

    def ontvang(self, payload: bytes) -> None:
        try:
            antwoord = json.loads(payload.decode("utf-8", "replace"))
        except ValueError:
            return
        if not isinstance(antwoord, dict):
            return
        if (toekomst := self._open.get(str(antwoord.get("id")))) and not toekomst.done():
            toekomst.set_result(antwoord)

    def _werk_bij(self, antwoord: dict) -> None:
        if isinstance(antwoord.get("aan"), bool):
            self.aan = antwoord["aan"]
        if "over" in antwoord:
            self.over = antwoord["over"] if isinstance(antwoord["over"], int) else None
        if isinstance(antwoord.get("vast"), str):
            self.vast = antwoord["vast"]
        self.hub._bijgewerkt()

    # ------------------------------------------------------------------ Wat de bewoner kan

    async def stand(self) -> None:
        antwoord = await self._verzoek("stand")
        self.wijk_reden = antwoord.get("reden") if antwoord.get("aan") else None

    async def zet(self, aan: bool) -> None:
        antwoord = await self._verzoek("aan" if aan else "uit")
        self.wijk_reden = antwoord.get("reden") if antwoord.get("aan") else None
        self.hub._log(0, "Uitleg in gewone taal " + ("aangezet" if aan else "uitgezet") + " in Home Assistant")
        if aan:
            await self.leg_uit(opnieuw=True)
        else:
            self.uitleg, self.uitleg_reden = None, None
            self.hub._bijgewerkt()

    async def leg_uit(self, opnieuw: bool = False) -> str:
        """De uitleg van het plan. Zonder taalmodel: de vaste zin uit de cijfers, met de reden."""
        self._uitleg_gevraagd = time.time()
        antwoord = await self._verzoek("uitleg", opnieuw=opnieuw)
        if antwoord.get("ok") and isinstance(antwoord.get("tekst"), str):
            self.uitleg, self.uitleg_reden, self.uitleg_op = antwoord["tekst"], None, time.time()
        else:
            self.uitleg_reden = antwoord.get("reden")
        self.hub._bijgewerkt()
        return self.uitleg or self.vast or self.uitleg_reden or ""

    async def stel(self, vraag: str) -> dict:
        """Een vraag over het plan. Geeft {"antwoord", "over"}; zonder antwoord een TaalFout met de reden."""
        vraag = (vraag or "").strip()[:500]
        if not vraag:
            raise TaalFout("Typ eerst een vraag.")
        if self.bezig:
            raise TaalFout("Er loopt al een vraag; even geduld.")
        self.bezig, self.vraag, self.antwoord, self.antwoord_reden = True, vraag, None, None
        self.hub._bijgewerkt()
        try:
            antwoord = await self._verzoek("vraag", vraag=vraag, eerder=self.gesprek[-GESPREK:])
        except TaalFout as fout:
            self.antwoord_reden = str(fout)
            raise
        finally:
            # Altijd: ook bij een fout ziet de sensor meteen waarom.
            self.bezig = False
            self.hub._bijgewerkt()
        if not antwoord.get("ok") or not isinstance(antwoord.get("tekst"), str):
            self.antwoord_reden = antwoord.get("reden") or "Het taalmodel gaf geen antwoord."
            self.hub._bijgewerkt()
            raise TaalFout(self.antwoord_reden)
        self.antwoord, self.antwoord_op = antwoord["tekst"], time.time()
        self.gesprek = (self.gesprek + [{"b": True, "t": vraag}, {"b": False, "t": self.antwoord}])[-GESPREK:]
        self.hub._bijgewerkt()
        return {"antwoord": self.antwoord, "over": self.over}

    def nieuw_gesprek(self) -> None:
        self.gesprek, self.vraag, self.antwoord, self.antwoord_reden = [], None, None, None
        self.hub._bijgewerkt()

    # ------------------------------------------------------------------ Vanzelf

    async def bij_verbinding(self) -> None:
        try:
            await self.stand()
            if self.aan:
                await self.vanzelf()
        except TaalFout:
            pass

    async def vanzelf(self) -> None:
        """Bij een nieuw plan: de uitleg verversen, hooguit eens per uur."""
        if not self.aan or time.time() - self._uitleg_gevraagd < UITLEG_ELKE_S:
            return
        try:
            await self.leg_uit()
        except TaalFout:
            pass

    def info(self) -> dict:
        return {"aan": self.aan, "vragen_over": self.over}
