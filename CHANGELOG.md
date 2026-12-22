# Changelog

## 0.19.0

**Herstart nodig:** de nieuwe versie gaat pas werken na een herstart van Home Assistant.

- **Geen verspringende status meer met een Link-hub erbij.** Heb je naast Home Assistant ook een Link-hub, dan meldden
  ze allebei de stand van het energieplan aan de webapp, zonder te zeggen wie wat meldde. De webapp liet dan om de paar
  minuten de andere zien, bijvoorbeeld “Je batterij wordt nog niet gestuurd” terwijl Home Assistant hem wel stuurt.
  Home Assistant zegt nu bij elke melding dat hij van Home Assistant komt.

## 0.18.0

**Herstart nodig:** de sensor Energieplan heeft nieuwe kenmerken. Herstart Home Assistant na de update.

- **Zonnepanelen begrenzen als terugleveren geld kost.** Is de terugleverprijs negatief, dan zegt het plan dat nu met
  de kenmerken `zon_begrenzen` (waar of onwaar) en `zon_max_w` (wat je panelen dan mogen: je verbruik plus wat de
  batterij laadt) op de sensor *Energieplan*. Met `zon_begrenzen_van` en `zon_begrenzen_tot` zie je het eerstvolgende
  blok. Home Assistant begrenst je omvormer niet zelf; maak een automatisering die bijvoorbeeld *nul-export* van je
  omvormer aanzet zolang `zon_begrenzen` waar is, en weer uit als het onwaar wordt (de namen van je sensor en schakelaar
  kunnen anders zijn):

  ```yaml
  trigger:
    - platform: template
      value_template: "{{ state_attr('sensor.zonneburen_energieplan', 'zon_begrenzen') }}"
  action:
    - service: switch.turn_on
      target: { entity_id: switch.mijn_omvormer_nul_export }
  ```

## 0.17.0

**Herstart nodig:** de integratie meldt nu of je huis een batterij heeft. Herstart Home Assistant na de update en
ververs daarna de browser (Ctrl+F5).

- **Ook zonder batterij een goed overzicht.** Heeft je huis geen batterij, dan heet de eerste kaart *Je huis*, zonder
  lege laadring en zonder het vak *Batterij nu*. De tijdlijn van het energieplan toont dan geen laadlijn en geen
  batterijstanden, en de tabel per kwartier laat de kolommen *Batterij* en *Lading* weg. Het plan stuurt dan alleen
  je apparaten.
## 0.16.1

**Herstart niet nodig:** alleen de kaarten zijn veranderd. Ververs de browser (Ctrl+F5).

- **Het plan in gewone taal, op het overzicht.** De kaart *Je batterij*, het eerste blok van het tabblad Overzicht
  in het paneel Energieplan, toont nu onderaan de uitleg van het plan in gewone woorden. Daaronder stel je een
  vraag over je plan en zie je het antwoord, met knoppen *Opnieuw uitleggen*, *Nieuw gesprek* en *Uitzetten*.
  Staat de uitleg uit, dan zie je de korte zin uit de cijfers en een knop om hem aan te zetten.
- Op een eigen dashboard zet je dit deel uit met de optie *Uitleg in gewone taal en vragen tonen* van de kaart.

## 0.16.0

**Herstart nodig:** ja, er is Python-code gewijzigd.

- **Veilig als Home Assistant wegvalt.**
  - Deye/Sunsynk: laden van het net, vasthouden, rust en terugleveren staan alleen nog in een venster rond nu (een half
    uur terug tot anderhalf uur vooruit); de rest van de dag zelfverbruik. Valt Home Assistant weg, dan stopt de omvormer
    er binnen twee uur zelf mee. Zonder tijd-entiteiten blijven de vaste tijden staan en krijgt alleen het programma van
    nu de opdracht. Bij Export First houdt de batterij buiten het venster zijn lading vast in plaats van naar het net
    leeg te lopen.
  - Batterij met een setpunt (number-entiteit, zoals Victron, Marstek of SolarEdge): bij het afsluiten van Home Assistant
    eerst terug naar 0 en de eigen stand. Liep Home Assistant vast terwijl de integratie stuurde, dan zet ze de batterij
    na de herstart terug als er niet meteen weer gestuurd wordt.
  - Lukt sturen 10 minuten niet, dan krijg je een melding, en weer een als het werkt.
- **Het plan in gewone taal, en vragen stellen.** Het taalmodel draait op de server van de wijk; Home Assistant heeft
  geen eigen sleutel nodig.
  - Schakelaar *Uitleg in gewone taal*: dezelfde keuze als in de webapp.
  - Sensor *Uitleg energieplan*: wat de batterij vandaag en vannacht doet en waarom, ververst bij een nieuw plan en
    hooguit eens per uur. Staat het taalmodel uit, dan de vaste zin uit de cijfers.
  - Tekstveld *Vraag aan je energieplan* met de sensor *Antwoord over je energieplan*, en de knoppen *Leg het plan
    opnieuw uit* en *Nieuw gesprek over het plan*.
  - Dienst `zonneburen.vraag_aan_plan` met het antwoord terug, voor scripts en automatiseringen.
  - Hooguit 20 vragen per huis per dag. Het model krijgt alleen de cijfers van het plan, nooit je naam of adres.

## 0.15.0

**Herstart nodig:** ja, er is Python-code gewijzigd.

- **Meer van de slimme meter via de Zonneburen Link.** Naast netvermogen, fasen, totalen en gas krijgt het apparaat van
  de Link nu ook:
  - het tarief van nu (dal of normaal);
  - afname en teruglevering per tarief (dal T1, normaal T2), los te gebruiken in het Energie-dashboard;
  - water, als er een watermeter aan de slimme meter hangt;
  - in België het kwartiervermogen en de maandpiek van het capaciteitstarief;
  - onder Diagnose: stroomonderbrekingen (kort en lang), spanningsdips en spanningspieken.
- Er komen alleen sensoren voor wat je meter meldt. Deze waarden ververst Home Assistant elke 30 seconden. Het
  serienummer van je meter komt niet in Home Assistant.
- Stuurt de meter even geen telegrammen, dan zijn deze sensoren *niet beschikbaar* in plaats van dat ze een oude waarde
  tonen.

## 0.14.0

**Herstart nodig:** ja, er is Python-code gewijzigd.

- **Meerdere hubs in één huis.** Heb je naast Home Assistant ook een Zonneburen Link-hub (bijvoorbeeld met een paneel),
  dan koppel je die gewoon aan hetzelfde huis. Eén hub regelt: hij meet voor de wijk, voert het energieplan uit en
  schakelt je apparaten. De andere kijkt mee. Welke regelt kies je in de webapp onder Mijn hub.
- Home Assistant voert alleen opdrachten uit die voor hem bedoeld zijn, en zegt in zijn antwoord wie hij is.
- Kijkt Home Assistant mee, dan stuurt hij geen telemetrie voor de wijk, volgt hij geen energieplan en schakelt hij
  niets. Stond de batterij op het plan, dan gaat die terug naar zijn eigen stand.
- Een Link-hub van je eigen huis geeft geen melding *Er stuurt nog een hub op dit adres* meer.
- **Huisinstellingen één keer.** Locatie, zonnepanelen (vermogen, helling, richting), batterijgrootte en hoofdzekering
  houdt Zonneburen gelijk op alle hubs van je huis. Wijzig je ze ergens, dan nemen de andere hubs het over.

## 0.13.0

**Herstart nodig:** ja, er is Python-code gewijzigd en Home Assistant moet de nieuwe netwerkmelding leren kennen.

- **Zonneburen Link vanzelf gevonden.** Staat er een Zonneburen Link op je netwerk, dan meldt Home Assistant *Gevonden:
  Zonneburen Link*. Na *Toevoegen* krijg je een apparaat met de sensoren van de slimme meter: netvermogen, vermogen,
  spanning en stroom per fase, afname en teruglevering totaal en gas. Ze zijn direct bruikbaar in het Energie-dashboard.
  Er komen alleen sensoren voor wat de Link meet. Home Assistant leest alleen; de Link blijft zelf meten, sturen en plannen.
- Staan de meetwaarden op de Link achter het beheerwachtwoord, dan vraagt Home Assistant dat wachtwoord. Wijzig je het
  later, dan vraagt Home Assistant het opnieuw.
- **Toevoegen begint met een keuze:** *Mijn huis met de wijk* (zoals voorheen) of *Een Zonneburen Link op mijn
  netwerk* (met de hand, als hij niet vanzelf verschijnt).

## 0.12.0

**Herstart nodig:** ja, er is Python-code gewijzigd. Daarna bij Zonneburen → Configureren → Sensoren de netsensor en de
reserve controleren.

- **Reserve-netsensor.** Een tweede netsensor die het overneemt als de eerste geen waarde geeft. Bij een Deye wordt het
  netvermogen van de Deye de netsensor (die leest de meter op de hoofdaansluiting, zoals een Eastron, zelf uit: sneller
  en nauwkeuriger) en de P1-meter de reserve. Bij andere omvormers blijft de P1-meter voorop en wordt het netvermogen
  van de omvormer de reserve.
- **Waarschuwing.** Draait de integratie op de reserve, dan meldt de gezondheidscheck dat (ook in de webapp), en de
  energieplan-sensor krijgt het attribuut `waarschuwing`. Zonder enige netmeting staat daar dat het plan met een
  verwachting rekent. Het live-bericht naar de server krijgt `netbron` (`reserve` of leeg).
- De sturing kijkt naar de leeftijd van de sensor die echt meet (de reserve als die het overnam).

## 0.11.0

**Herstart nodig:** ja, er is Python-code gewijzigd.

- **Gezondheidscheck.** Elke minuut kijkt de integratie, zonder iets te sturen, of alles doet wat het moet:
  - kan het teken van de netsensor kloppen (meer teruglevering dan zon en batterij samen kan niet);
  - klopt het teken van de batterijsensor (de lading stijgt niet terwijl hij ontlaadt);
  - laadt de batterij als het plan van het net laat laden;
  - Deye: laad- en ontlaadstroom niet op 0 A, tijdprogramma aan, tijden zoals Zonneburen ze zette;
  - zijn apparaten en hun vermogenssensoren bereikbaar, en is er een stroomprijs voor nu.
- Een nieuwe afwijking komt één keer als melding (mail of push via de webapp); een opgeloste staat in het logboek.
- De uitkomst gaat mee naar de webapp (Mijn hub → Gezondheid). Een laadstroom van 0 A los je daar op met
  **Herstellen** (opdracht `herstel`).

## 0.10.4

**Herstart nodig:** ja, er is Python-code gewijzigd.

- **Geen geschat verbruik als meting.** Een boiler of thermostaat zonder vermogenssensor meldt geen vermogen meer.
  Voorheen telde de webapp de aan-tijd maal het opgegeven vermogen (een warmtepompboiler kwam zo op 60 kWh). Een
  ander apparaat zonder sensor meldt het opgegeven vermogen met de vlag `powerGeschat`; de webapp toont dat als
  schatting. Live-vermogen is alleen nog gemeten vermogen.
- **P1-meter boven de omvormer.** Bij het zoeken naar sensoren gaat een slimme meter (HomeWizard P1, DSMR,
  P1 Monitor, of een sensor met "p1" in de naam) voor het netvermogen van een omvormer (een CT-klem), ook als het
  Energie-dashboard die CT gebruikt. Bestaande instellingen veranderen niet; het voorstel geldt bij opnieuw zoeken.
- **Batterij kon niet laden: ook in het logboek.** De waakhond voor een laad- of ontlaadstroom van 0 A meldt dat
  nu ook in het logboek in de webapp.
- Test voor rust → zelfverbruik → netladen met een herstart van Home Assistant midden in rust.

## 0.10.3

**Herstart nodig:** ja, er is Python-code gewijzigd.

- **Deye: de accu laadt weer na "rust".** In de stand *Batterij rust* zette Zonneburen de maximale laad- en
  ontlaadstroom op 0 A. Daarna kwam alleen de ontlaadstroom terug: de eigen stand was bewaard in 0.8, toen de
  laadstroom nog niet beheerd werd. De accu kon zo dagen niet laden.
  - Rust gaat nu via de tijdprogramma's: niet van het net laden (Disabled), de lading van de programma's op de lading
    van nu. De stromen blijven staan. Zon die over is, mag de accu nog in.
  - Wat Zonneburen gaat veranderen en nog niet bewaard is, wordt eerst bewaard (op schijf, niet alleen in het geheugen).
  - Een stroom van 0 A geldt nooit als eigen stand. Ontbreekt er een, dan zet Zonneburen de stroom die bij het
    maximale vermogen hoort.
  - Waakhond: staat de laad- of ontlaadstroom op 0 A terwijl Zonneburen stuurt, dan komt er een waarschuwing in het
    logboek en zet Zonneburen hem meteen terug.
  - Start Home Assistant terwijl *Energieplan uitvoeren* uit staat, maar er staat nog een bewaarde stand, dan gaat
    die eerst terug.
- **Boiler nooit boven wat het toestel kan.** Vraagt het plan 65 °C en kan de boiler tot 60 °C, dan stuurt
  Zonneburen naar 60 °C en meldt dat één keer. Staat de boiler al op temperatuur, dan staat dat in de status.
- **Plansensor per apparaat.** Een apparaat zonder Home Assistant-entiteit krijgt meteen zijn sensor; die stond
  eerst op *niet beschikbaar* tot het plan het apparaat noemde. De naam volgt het apparaat. Een sensor van een
  apparaat dat er niet meer is, wordt opgeruimd.

## 0.10.2

**Herstart niet nodig:** alleen de kaarten zijn veranderd. Ververs de browser (Ctrl+F5).

- In het paneel heet het tabblad *Per kwartier* nu **Energieplan**.
- Het energieplan kun je op drie manieren bekijken:
  - **Weergave:** *Blokken* (de standaard) zet kwartieren met dezelfde stand en dezelfde apparaten samen in één
    regel: van–tot, duur, hoeveel de batterij laadt of levert, lading van–tot, gemiddelde prijs. *Per kwartier*
    is de tabel zoals voorheen.
  - **Tonen:** alles, alleen ingrepen, of (per kwartier) alleen de kwartieren waarin iets verandert.
  - **Bereik:** de komende 24 uur of het hele plan.
- Je kiest zelf welke kolommen je ziet: prijs, zon, verbruik, batterij, net, netdoel en lading. De browser onthoudt
  je keuze.
- Bovenaan staat een samenvatting: hoeveel de batterij laadt en levert, hoeveel er van het net komt en terug
  gaat, en het goedkoopste moment.
- De kaart `zonneburen-kwartier-card` heeft de nieuwe opties ook in de kaarteditor (weergave, tonen, bereik,
  samenvatting). De oude instelling `filter` werkt nog.

## 0.10.1

**Herstart nodig:** ja, er is Python-code gewijzigd.

- **Telemetrie per apparaat.** Het gemeten vermogen van elk apparaat gaat mee in de telemetrie (`apparaten_w`).
  Zo kan de webapp de auto, de boiler en het witgoed uit het basisverbruik halen. Voorheen telden ze dubbel in
  de verbruiksverwachting.
- **Warmtepompboiler.** Haalt de boiler geen 60 °C, dan slaat Zonneburen de legionellaspoeling over. Je krijgt
  een melding dat je de desinfectiefunctie van het toestel zelf gebruikt.
- **Geen waarschuwing meer bij subapparaten.** Bij het zoeken naar apparaten kwam er een waarschuwing over
  `ChildDeviceEntry` (Home Assistant 2026.11). Die is weg.

## 0.10.0

**Herstart nodig:** ja. Er zijn nieuwe entiteiten: per wasmachine, vaatwasser of droger *slim starten*,
*nu starten* en *klaar om*.

### Apparaten veilig sturen
- Warmtepompen, airco's en elektrische verwarming gaan nooit meer uit. Zonneburen verschuift alleen hun
  temperatuur, binnen comfortgrenzen, en verandert `hvac_mode` nooit.
- Boilers gaan nooit uit. Zonneburen verhoogt alleen de temperatuur, nooit onder je eigen temperatuur.
- Zet je de temperatuur zelf anders, dan wordt dat de nieuwe basis en wacht Zonneburen vier uur.
- Cloud-integraties krijgen hooguit één schrijfactie per half uur per entiteit. De sturing stopt als er
  vandaag minder dan 30 aanroepen over zijn.
- Witgoed op een stekker:
  - De stekker gaat nooit uit terwijl het apparaat draait.
  - Met *slim starten* en *klaar om* draait het programma één keer, op het beste moment voor je eindtijd.
  - Het programma loopt in één keer door tot het klaar is, en daarna blijft de stekker aan.
- Na *terug naar slim regelen* verandert er pas iets bij het volgende blok in het plan.
- Bij stoppen, verwijderen of herladen gaat alles terug naar je eigen stand. Hetzelfde gebeurt als de
  verbinding langer dan 10 minuten weg is.
- Elk gekoppeld apparaat heeft meteen zijn plan-sensor, ook voordat er een plan is.

## 0.9.0

**Herstart nodig:** ja. Er zijn nieuwe instellingen en de configuratie wordt omgezet.

### Deye / Sunsynk: volledig sturen
- De integratie stuurt nu de volledige Deye (niveau A). Dat omvat de werkmodus, het programmavermogen, de maximale laad- en ontlaadstroom, netladen aan of uit en de maximale export.
- Standen:
  - Netladen gebruikt het doel en het vermogen uit het plan.
  - Zelfverbruik zet de omvormer op Zero Export To CT, tot je minimale lading.
  - Vasthouden en alleen zon zetten de ondergrens op de lading van nu.
  - Standby zet alle stromen op 0.
  - Netontladen gebruikt Export First, maar alleen als je *terugleveren toestaan* aanzet.
- Je eigen instellingen worden bewaard. Ze gaan terug bij uitzetten, herladen of verwijderen, en bij een pauze, een noodstop of als er geen plan is. Bij het afsluiten van Home Assistant gaan ze niet terug.
- Zuinig schrijven:
  - Elke instelling hooguit één keer per vijf minuten, behalve bij een nieuwe stand.
  - Kleine verschillen worden niet geschreven.
  - Elke opdracht heeft een time-out van 10 s.
  - Na drie mislukte pogingen krijg je een reparatiemelding en gaan je eigen instellingen terug.
- De hoofdzekering wordt bewaakt met fasestroomsensoren, in stappen van 10 A per 10 s.
- Aan de webapp meldt de integratie nu ook je minimale lading, de maximale lading van het net, het maximale laad- en ontlaadvermogen en dat de omvormer zelf op zijn meter regelt.
- Migratie: stond je Deye nog op het profiel vermogen (bijvoorbeeld `input_number.zonneburen_accu_vermogen`), dan wordt hij automatisch omgezet naar tijdprogramma's.

## 0.8.2
- Deye volgt de stand van het plan, niet het teken van het vermogen.
