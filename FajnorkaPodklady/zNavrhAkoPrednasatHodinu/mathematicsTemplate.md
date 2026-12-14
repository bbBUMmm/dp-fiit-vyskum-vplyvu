### Veci, ktoré treba spomenúť na úvod hodiny:
(v triede, kde ste hodinu spustili tlačidlom Bez AI (K), asistenta nespomínajte)

že toto nie je 'obyčajná hodina' v tom zmysle, že
na tejto hodine pri riešení úloh máte k dispozícii
nástroj umelej inteligencie (asistenta). 100 % treba spomenúť,
že ho môžu používať bez obmedzenia, nebude sa za to trestať
a že hodnotenie a bonusové body dostanú aj tí, ktorí
asistenta používali, ale aj tí, ktorí ho nepoužívali. Takže
nech sa snažia vyriešiť čo najviac úloh a čo
najkvalitnejšie.

povedať, že na začiatku hodiny budú mať test, ktorý sa
nebude hodnotiť a ktorého cieľom je zistiť, či sa s témou,
ktorá sa ide vyučovať, už stretli. (asi sa
nebude hodnotiť, alebo nie som istý, či to treba povedať alebo
nie)

povedať explicitne, že na konci hodiny tiež bude test a
že za dobre spravený test na konci hodiny môžu získať bonusové
body (asi) (podstatné je, aby vedeli, že na konci hodiny ich
čaká test).

<< teraz spustiť 'Vstupný test (M1-T1)' >>


### chyby / preklepy v materiáloch
V podkladoch je niekoľko chýb vo výpočtoch. Možno potrebujú opravu:

List 28, Príklad 1 (a = 7 cm, b = 4 cm, α = 64°): sin 64° ≈ 0,899,
nie 0,844. Obsah je S = 28 · 0,899 ≈ 25,17 cm², nie 23,63 cm².
V riešení je „∆ APT“; ide o trojuholník APD.

Cvičenie, Príklad 1 (a = 25,3 cm, b = 13,8 cm, α = 86°): súčin
25,3 · 13,8 = 349,14, nie 324,3, a sin 86° ≈ 0,998. Obsah je asi
348,3 cm², nie 323,51 cm². Obvod 78,2 cm je správne.

Cvičenie, Príklad 2: na liste 28 sa pýta obsah, hoci je zadaný;
riešenie na liste 29 počíta obvod. Taký rovnobežník však
neexistuje: z čísel vychádza a ≈ 3,57 cm a b ≈ 2,68 cm, ale výška
na stranu a nemôže byť dlhšia ako strana b (4,7 cm > 2,68 cm).
V aplikácii je preto v úlohe U5 výška v_a = 2,1 cm; potom
a = 8 cm, b = 6 cm a o = 28 cm.

Cvičenie, Príklad 3: správne je S' = 1,14 b · 1,21 v_b
= 1,3794 · b · v_b (v riešení je „12,1“ a „0,38“). Záver „obsah sa
zväčší asi o 38 %“ platí, presne o 37,94 %.

List 29, kosoštvorec, Príklad 1 (a = 12 cm, α = 27°): obsah je
144 · 0,454 ≈ 65,38 cm². Posledný riadok „S = 23,63“ je preklep
z príkladu o rovnobežníku.

List 29, Príklad 2: „uhlopriečky rovnobežníka sa rozpoľujú a sú
na seba kolmé“. Kolmé sú len uhlopriečky kosoštvorca, nie každého
rovnobežníka.

List 29, Poznámka na konci: „Ak je rovnobežník daný dĺžkami jeho
uhlopriečok, môžeme použiť vzorec S = u₁ · u₂ / 2.“ To platí len
pre kosoštvorec (kolmé uhlopriečky). Pre iný rovnobežník je
S = (u₁ · u₂ / 2) · sin φ. Je to častá chyba žiakov, preto túto
vetu neukazujte neopravenú.

Definície „rovnobežník (kosoštvorec) je štvoruholník, ktorého
vnútorné uhly nie sú pravé“ opisujú kosodĺžnik (kosoštvorec bez
štvorca). Vo výklade hovoríme, že rovnobežník má protiľahlé strany
rovnobežné a rovnako dlhé a kosoštvorec je rovnobežník so štyrmi
rovnakými stranami; všetky vzorce platia aj pre obdĺžnik a štvorec.


### návrh štruktúry hodiny:
výklad obvodu a obsahu rovinných útvarov, začať obvodom a obsahom
rovnobežníka, potom kosoštvorec.

basic flow v každom bloku: najprv výklad jedného vzorca alebo spôsobu,
ako to vypočítať → potom spustiť animáciu, ktorá tento postup ukáže
krok za krokom, a krátko vysvetliť, prečo tak funguje → hneď za tým
na to dať úlohu (krátky príklad na minútu; na konci bloku povinná
úloha, ak k bloku patrí)

1. výklad "Rovnobežník a jeho vlastnosti
   Strany, uhly, uhlopriečky; obdĺžnik, štvorec a kosoštvorec sú tiež
   rovnobežníky."
   animácia 'Vlastnosti rovnobežníka', príklad 'Uhly v rovnobežníku'
   potom 'Odhad vlastného výkonu' a povinná úloha Ú4

2. výklad "Obvod rovnobežníka"
   animácia 'Obvod troma spôsobmi' (ten istý obvod troma spôsobmi
   a naopak: z obvodu druhá strana), príklad 'Obvod rovnobežníka'
   povinná úloha Ú2

3. výklad "Výška a obsah rovnobežníka zo strany a výšky"
   príklad 'Ktorá úsečka je výška?'
   animácia 'Z rovnobežníka obdĺžnik' (prečo S = a · v_a), príklad
   'Obsah s výškou', animácie 'Rovnaký základ, rovnaká výška' a 'Obsah
   dvoma spôsobmi' (so stranou a aj so stranou b), príklad 'Výška na
   druhú stranu'
   povinné úlohy Ú1 a Ú5

4. výklad "Ako sa mení obsah, keď meníme rozmery"
   animácia 'Zmena rozmerov v percentách', príklad 'Väčšia strana,
   menšia výška'
   povinná úloha Ú7

5. výklad "Obsah zo strán a uhla medzi nimi"
   animácia 'Výška zo sínusu', príklad 'Obsah zo strán a uhla'
   povinná úloha Ú3

6. príklad s uhlopriečkami: výklad "Obsah z uhlopriečok a uhla medzi
   nimi", animácia 'Obsah z uhlopriečok', vzorec, príklad 'Uhlopriečky
   a uhol medzi nimi'
   (povinná úloha Ú6 je až po bloku 7, lebo jej druhá časť je
   o kosoštvorci)

7. výklad "Kosoštvorec"
   animácia 'Kosoštvorec: obvod a obsah'
   animácia 'Kosoštvorec je polovica obdĺžnika', príklad 'Kosoštvorec
   z uhlopriečok'
   animácia 'Pytagorova veta v kosoštvorci', príklad 'Strana
   kosoštvorca'
   povinné úlohy Ú6 a Ú8

8. záver: zopakovanie, 'Kosoštvorec a štvorec', 'Postup riešenia',
   'Výstupný lístok', test na konci hodiny


### materiál pre prednášku:
podklady: FajnorkaPodklady/MATHEMATICS/28. Obvod a obsah rovnobežníka.pdf
a 29. Obvod a obsah kosoštvorca.pdf (čísla v príkladoch sú opravené
podľa časti chyby / preklepy v materiáloch). Žiaci potrebujú
kalkulačku; hodnoty sínusov dostanú v zadaniach.

<< teraz spustiť 'NÁZOV' >> = v paneli učiteľa stlačte Spustiť pri tomto názve:
- Ú1 – Ú8 sú v boxe Mandatory úlohy. Spustenú úlohu žiaci hneď riešia.
  Ďalší blok začnite, keď väčšina žiakov má spustené úlohy hotové
  (v riadku úlohy: hotovo).
- testy a Hodina sú tlačidlá častí hore v paneli.
- ostatné je v Knižnici aktivít na karte Matematika — obvod a obsah
  rovnobežníka a kosoštvorca (Odhad vlastného výkonu a Výstupný lístok
  na karte Všeobecné). Aktivita ostane žiakom na obrazovke, kým
  nestlačíte Ukončiť aktivitu. Pri otázkach so správnou odpoveďou pred
  tým stlačte Zverejniť výsledky triede (žiaci uvidia správnu odpoveď).

na tabuľu = napíšte alebo nakreslite na tabuľu

1. Rovnobežník a jeho vlastnosti

po vstupnom teste:
<< teraz spustiť 'Hodina' >>

Dnešná téma je obvod a obsah rovnobežníka a kosoštvorca. Obsah
obdĺžnika poznáte: strana krát strana. Dnes zistíme, prečo to pri
rovnobežníku neplatí a čo platí namiesto toho.

Rovnobežník je štvoruholník, ktorého protiľahlé strany sú rovnobežné
a rovnako dlhé. Strany označujeme a a b: AB a CD majú dĺžku a, BC a DA
dĺžku b. Protiľahlé uhly sú rovnaké a dva susedné uhly majú spolu
180°. Uhlopriečky AC a BD sa pretínajú v bode S a navzájom sa
rozpoľujú: bod S je stredom oboch. Obdĺžnik aj štvorec sú tiež
rovnobežníky, len majú pravé uhly. Kosoštvorec je rovnobežník, ktorý
má všetky štyri strany rovnako dlhé.

na tabuľu: šikmý rovnobežník ABCD (AB dole, CD hore), označte a, b,
uhol α pri vrchole A a uhlopriečky s bodom S

<< teraz spustiť 'Vlastnosti rovnobežníka' >>

Prečo majú susedné uhly spolu 180°: strana BC je rovnobežná s AD,
preto zviera s predĺžením strany AB rovnaký uhol α ako strana AD.
Uhol β a tento uhol α spolu tvoria priamy uhol, teda 180°.

<< teraz spustiť 'Uhly v rovnobežníku' >>

Správne je 108°, lebo 180° − 72° = 108°. Uhol pri C je rovnaký ako
pri A (72°), uhol pri D rovnaký ako pri B (108°).

<< teraz spustiť 'Odhad vlastného výkonu' >>

<< teraz spustiť 'Ú4' >>

2. Obvod rovnobežníka

Obvod je súčet dĺžok všetkých strán, teda dĺžka cesty okolo útvaru.
Rovnobežník má dve strany a a dve strany b. Obvod sa preto dá
vypočítať troma spôsobmi a všetky dajú to isté.

na tabuľu:
```
o = a + b + a + b = 2a + 2b = 2 · (a + b)
```

<< teraz spustiť 'Obvod troma spôsobmi' >>

Keď poznáme obvod a jednu stranu, ideme naopak: polovica obvodu je
a + b, od nej odčítame známu stranu. Príklad z listu, ešte
s obdĺžnikom: obdĺžnik má obvod 41 m a stranu a = 15 m. Polovica
obvodu je 20,5 m, preto b = 20,5 − 15 = 5,5 m. Obsah obdĺžnika je
15 · 5,5 = 82,5 m².

na tabuľu:
```
41 = 2 · (15 + b)  →  20,5 = 15 + b  →  b = 5,5 m
S = a · b = 15 · 5,5 = 82,5 m²
```

<< teraz spustiť 'Obvod rovnobežníka' >>

Správne je 34 cm: 2 · (11 + 6) = 34 cm.

<< teraz spustiť 'Ú2' >>

3. Výška a obsah zo strany a výšky

Výška rovnobežníka na stranu a je vzdialenosť priamok AB a CD. Je to
kolmica, napríklad z bodu D na priamku AB; jej pätu označíme P a jej
dĺžku v_a (v s indexom a). Podobne v_b je výška na stranu b.

<< teraz spustiť 'Ktorá úsečka je výška?' >>

Správne je kolmica z bodu D na priamku AB. Strana AD je šikmá, preto
je dlhšia ako výška. Výška sa rovná bočnej strane len vtedy, keď sú
uhly pravé – pri obdĺžniku.

Obsah rovnobežníka zistíme tak, že ho premeníme na obdĺžnik.

<< teraz spustiť 'Z rovnobežníka obdĺžnik' >>

Trojuholníky APD a BQC sú zhodné (Q je päta kolmice z bodu C na
predĺženie strany AB), preto má rovnobežník ABCD rovnaký obsah ako
obdĺžnik PQCD. Obdĺžnik má strany a a v_a. Obsah
rovnobežníka je teda súčin strany a výšky, ktorá k nej patrí. To isté
platí pre stranu b a jej výšku.

na tabuľu:
```
S = a · v_a = b · v_b
pozor: S nie je a · b (to platí len pre obdĺžnik)
```

<< teraz spustiť 'Obsah s výškou' >>

Správne je 9 · 4 = 36 cm². Šikmá strana 5 cm do obsahu nepatrí.

Z toho vyplýva niečo prekvapivé: ak rovnobežník nakláňame a strana aj
výška zostávajú rovnaké, obsah sa nemení.

<< teraz spustiť 'Rovnaký základ, rovnaká výška' >>

Obsah vypočítame s ktoroukoľvek stranou, len k nej musíme vziať jej
výšku. Keď poznáme jednu stranu s výškou, vypočítame obsah a z neho
výšku na druhú stranu.

<< teraz spustiť 'Obsah dvoma spôsobmi' >>

<< teraz spustiť 'Výška na druhú stranu' >>

Správne je 18 cm: obsah je 21 · 6 = 126 cm², preto v_b = 126 : 7 = 18 cm.

<< teraz spustiť 'Ú1' >>

<< teraz spustiť 'Ú5' >>

4. Ako sa mení obsah, keď meníme rozmery

Príklad z listu, ešte s obdĺžnikom: o koľko percent sa zmení obsah
obdĺžnika, ak stranu a zväčšíme o 10 % a stranu b zmenšíme o 20 %?
Zväčšiť o 10 % znamená vynásobiť číslom 1,1. Zmenšiť o 20 % znamená
vynásobiť číslom 0,8.

<< teraz spustiť 'Zmena rozmerov v percentách' >>

na tabuľu:
```
a' = 1,1 · a        b' = 0,8 · b
S' = a' · b' = 1,1 · 0,8 · a · b = 0,88 · S
obsah sa zmenší o 12 %
```

Percentá sa nesčítavajú, koeficienty sa násobia. Plus desať a mínus
dvadsať percent nie je mínus desať percent, ale mínus dvanásť. Rovnako
to platí pre rovnobežník: v S = a · v_a násobíme koeficient strany
a koeficient výšky.

<< teraz spustiť 'Väčšia strana, menšia výška' >>

Správne je, že sa obsah nezmení: 1,25 · 0,8 = 1.

<< teraz spustiť 'Ú7' >>

5. Obsah zo strán a uhla

Často nepoznáme výšku, ale poznáme obe strany a uhol medzi nimi.
Výšku vtedy dopočítame. Trojuholník APD je pravouhlý, jeho prepona je
strana b a odvesna oproti uhlu α je výška v_a.

na tabuľu:
```
sin α = v_a / b    →    v_a = b · sin α
S = a · v_a = a · b · sin α
```

<< teraz spustiť 'Výška zo sínusu' >>

Príklad z listu: strany rovnobežníka sú a = 7 cm, b = 4 cm a zvierajú
uhol 64°. Obvod je 2 · (7 + 4) = 22 cm. Sínus 64° je približne 0,899.
Obsah je 7 · 4 · 0,899, teda 28 · 0,899, čo je približne 25,17 cm².
Obsah je menší ako 7 · 4 = 28 cm²: keď uhol nie je pravý, sínus je
menší ako 1.

na tabuľu:
```
o = 2 · (7 + 4) = 22 cm
S = 7 · 4 · sin 64° = 28 · 0,899 ≈ 25,17 cm²
```

<< teraz spustiť 'Obsah zo strán a uhla' >>

Správne je 51 cm²: výška je 6 · 0,5 = 3 cm a obsah 17 · 3 = 51 cm².

<< teraz spustiť 'Ú3' >>

6. Obsah z uhlopriečok

Rovnobežník môžeme zadať aj uhlopriečkami u₁, u₂ a uhlom φ, ktorý
zvierajú. Dva trojuholníky z neho presunieme tak, že vznikne iný
rovnobežník s rovnakým obsahom. Pozrite sa ako.

<< teraz spustiť 'Obsah z uhlopriečok' >>

Nový rovnobežník APRC z animácie má strany u₁ a u₂ / 2 a uhol φ
medzi nimi.
Jeho obsah vypočítame ako v predchádzajúcom bloku: strana krát strana
krát sínus uhla, ktorý zvierajú.

na tabuľu:
```
S = u₁ · (u₂ / 2) · sin φ = (u₁ · u₂ / 2) · sin φ
```

Príklad z listu: uhlopriečky merajú 10 cm a 7 cm a zvierajú uhol 72°.
Sínus 72° je približne 0,951. Obsah je 10 · 7 / 2, teda 35, krát
0,951, čo je približne 33,29 cm².

na tabuľu:
```
S = (10 · 7 / 2) · sin 72° = 35 · 0,951 ≈ 33,29 cm²
```

<< teraz spustiť 'Uhlopriečky a uhol medzi nimi' >>

Správne je 22 cm²: (11 · 8 / 2) · 0,5 = 44 · 0,5 = 22 cm².

7. Kosoštvorec

Kosoštvorec je rovnobežník, ktorý má všetky štyri strany rovnako
dlhé. Preto platí všetko, čo sme si povedali o rovnobežníku, a obvod
je štyrikrát strana. Obsah je strana krát výška, alebo strana krát
strana krát sínus uhla.

na tabuľu:
```
o = 4a          S = a · v_a = a · a · sin α
```

<< teraz spustiť 'Kosoštvorec: obvod a obsah' >>

Príklad z listu, ten istý ako v animácii: kosoštvorec má stranu 12 cm
a uhol 27°. Obvod je 4 · 12 = 48 cm. Sínus 27° je približne 0,454,
takže obsah je 12 · 12 · 0,454, teda 144 · 0,454, čo je približne
65,38 cm².

na tabuľu:
```
o = 4 · 12 = 48 cm
S = 12 · 12 · sin 27° = 144 · 0,454 ≈ 65,38 cm²
```

Uhlopriečky kosoštvorca majú ešte jednu vlastnosť navyše: sú na seba
kolmé. Pozrite sa, čo z toho vyplýva pre obsah.

<< teraz spustiť 'Kosoštvorec je polovica obdĺžnika' >>

Keďže uhol medzi uhlopriečkami je 90° a sínus 90° je 1, zo vzťahu pre
rovnobežník zostane súčin uhlopriečok delený dvoma. Príklad z listu:
uhlopriečky 16 cm a 7 cm, obsah je 16 · 7 / 2 = 56 cm². Pozor: bez
sínusu to platí len pre kosoštvorec, lebo len jeho uhlopriečky sú
kolmé. Pri inom rovnobežníku treba sínus uhla medzi uhlopriečkami.

na tabuľu:
```
kosoštvorec:  S = u₁ · u₂ / 2     (len pri kolmých uhlopriečkach)
S = 16 · 7 / 2 = 56 cm²
```

<< teraz spustiť 'Kosoštvorec z uhlopriečok' >>

Správne je 66 cm²: 22 · 6 / 2 = 66 cm².

Z uhlopriečok vypočítame aj stranu kosoštvorca. Uhlopriečky sa
rozpoľujú a sú kolmé, preto ich polovice sú odvesny pravouhlého
trojuholníka a strana kosoštvorca je jeho prepona.

<< teraz spustiť 'Pytagorova veta v kosoštvorci' >>

na tabuľu:
```
a² = (u₁ / 2)² + (u₂ / 2)²
uhlopriečky 24 cm a 18 cm:  a = √(12² + 9²) = √225 = 15 cm
```

<< teraz spustiť 'Strana kosoštvorca' >>

Správne je 10 cm: polovice uhlopriečok sú 8 cm a 6 cm, a² = 64 + 36 = 100.

<< teraz spustiť 'Ú6' >>

<< teraz spustiť 'Ú8' >>

8. Záver a zopakovanie
zopakovať dôležité momenty z hodiny + spustiť animácie alebo úlohy,
ktoré ešte zostali v paneli.

dôležité momenty:
- obsah rovnobežníka je súčin strany a výšky, ktorá k nej patrí;
  výška je kolmá vzdialenosť protiľahlých strán, nie šikmá strana
- keď poznáme strany a uhol medzi nimi, výška je b · sin α a obsah je
  a · b · sin α; z uhlopriečok je obsah polovica ich súčinu krát sínus
  uhla medzi nimi
- kosoštvorec má štyri rovnaké strany a kolmé uhlopriečky, preto je
  jeho obvod 4a a obsah u₁ · u₂ / 2
- pri zmene rozmerov v percentách sa koeficienty násobia,
  percentá sa nesčítavajú

<< teraz spustiť 'Kosoštvorec a štvorec' >>

Správne je: len keď je to štvorec. Výška sa rovná strane len pri
pravých uhloch.

<< teraz spustiť 'Postup riešenia' >>

Správne poradie: náčrt, výška a pravouhlý trojuholník, výška zo
sínusu, obsah, kontrola.

ak zostane čas, prejsť spolu dve povinné úlohy:
1. Ú5: výška v_a patrí k strane a, preto zo vzťahu S = a · v_a
   vypočítame najprv a: 16,8 : 2,1 = 8 cm. Z pomeru 4 : 3 je
   b = 6 cm a obvod je 2 · (8 + 6) = 28 cm.
2. Ú8: zozbierať dve až tri odlišné zdôvodnenia, prečo má pravdu
   Fero (cez sínus, cez výšku, cez porovnanie so štvorcom), a nechať
   žiakov, nech ich porovnajú.

<< teraz spustiť 'Výstupný lístok' >>

<< teraz spustiť 'Test na konci hodiny (M1-T3)' >>


### zaujímavé príklady, ktoré treba prebrať
všetko, čo je na paneli učiteľa v predmete (animácie, krátke úlohy
a krátke otázky), v poradí, v akom idú:

| blok | názov na paneli | typ | čo ukazuje / správna odpoveď |
|---|---|---|---|
| 1 | Vlastnosti rovnobežníka | animácia | protiľahlé strany a uhly sú rovnaké, susedné uhly majú spolu 180°, uhlopriečky sa rozpoľujú; obdĺžnik, štvorec a kosoštvorec sú rovnobežníky |
| 1 | Uhly v rovnobežníku | rýchla otázka | 108° |
| 1 | Odhad vlastného výkonu (karta Všeobecné) | predpoveď | koľko z 8 úloh podľa seba vyriešia; výsledky nezverejňujte |
| 2 | Obvod troma spôsobmi | animácia | strany 9 cm a 4 cm: 9 + 4 + 9 + 4 = 2 · 9 + 2 · 4 = 2 · (9 + 4) = 26 cm; naopak z obvodu 26 cm a strany 9 cm je druhá strana 4 cm |
| 2 | Obvod rovnobežníka | predpoveď | 34 cm |
| 3 | Ktorá úsečka je výška? | rýchla otázka | kolmica z bodu D na priamku AB |
| 3 | Z rovnobežníka obdĺžnik | animácia | odstrihnutý trojuholník APD priložíme k strane BC, vznikne obdĺžnik so stranami a a v_a |
| 3 | Obsah s výškou | predpoveď | 36 cm² |
| 3 | Rovnaký základ, rovnaká výška | animácia | pri rovnakej strane a rovnakej výške je obsah rovnaký, nech je rovnobežník naklonený akokoľvek |
| 3 | Obsah dvoma spôsobmi | animácia | 6 · 4 = 24 cm² = 5 · v_b, preto v_b = 4,8 cm |
| 3 | Výška na druhú stranu | predpoveď | 18 cm |
| 4 | Zmena rozmerov v percentách | animácia | obdĺžnik 10 × 5 → 11 × 4: 50 cm² → 44 cm², 1,1 · 0,8 = 0,88, obsah o 12 % menší |
| 4 | Väčšia strana, menšia výška | predpoveď | nezmení sa (1,25 · 0,8 = 1) |
| 5 | Výška zo sínusu | animácia | v_a = b · sin α, S = a · b · sin α; 7 cm, 4 cm a 64° → S ≈ 25,17 cm² |
| 5 | Obsah zo strán a uhla | predpoveď | 51 cm² |
| 6 | Obsah z uhlopriečok | animácia | dva trojuholníky presunieme, vznikne rovnobežník so stranami u₁ a u₂ / 2: S = (u₁ · u₂ / 2) · sin φ |
| 6 | Uhlopriečky a uhol medzi nimi | predpoveď | 22 cm² |
| 7 | Kosoštvorec: obvod a obsah | animácia | o = 4a, S = a · a · sin α; strana 12 cm a uhol 27° → o = 48 cm, S ≈ 65,38 cm² |
| 7 | Kosoštvorec je polovica obdĺžnika | animácia | S = u₁ · u₂ / 2 |
| 7 | Kosoštvorec z uhlopriečok | predpoveď | 66 cm² |
| 7 | Pytagorova veta v kosoštvorci | animácia | a² = (u₁ / 2)² + (u₂ / 2)²; uhlopriečky 24 cm a 18 cm → a = 15 cm |
| 7 | Strana kosoštvorca | predpoveď | 10 cm |
| 8 | Kosoštvorec a štvorec | rýchla otázka | len keď je to štvorec, teda keď má pravé uhly |
| 8 | Postup riešenia | zoraď kroky | náčrt → výška a pravouhlý trojuholník → výška zo sínusu 5 · 0,643 = 3,215 cm → obsah 11 · 3,215 ≈ 35,4 cm² → kontrola jednotky a či je obsah menší ako 11 · 5 |
| 8 | Výstupný lístok (karta Všeobecné) | reflexia | čo by vedeli vysvetliť a čo im nie je jasné |
