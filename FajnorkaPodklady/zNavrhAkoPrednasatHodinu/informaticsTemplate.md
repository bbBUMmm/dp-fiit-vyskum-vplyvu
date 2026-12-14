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

<< teraz spustiť 'Vstupný test (I1-T1)' >>

### návrh štruktúry hodiny:
v každom bloku rovnaký princíp: výklad → animácia, ktorá sa prehrá
na obrazovke → hneď po tom krátky príklad alebo pár príkladov na
minútu, pár minút → na konci bloku povinná úloha (ak k bloku patrí)

1. výklad "Základné pojmy a prostredie Python
   Program, algoritmus, syntax, spustenie programu v IDLE."
   diagram 'Čo je program', animácia 'Algoritmus: najväčšie číslo'
   hneď po tom krátka úloha (otvorená otázka) na minútu 'Čo je algoritmus?'
   (a na vyriešenie tejto úlohy môžu používať AI)

2. výklad "Premenné
   Vytváranie premenných, priradenie a zmena hodnoty."
   animácie 'Priradenie krok za krokom', 'Premenná si pamätá hodnotu'
   príklady 'Koľko je x?', 'Ktorý názov premennej je zlý?'
   potom 'Odhad vlastného výkonu' a povinná úloha Ú1

3. výklad "Základné dátové typy
   Celé čísla (int), desatinné čísla (float), textové reťazce (str),
   logické hodnoty (bool), funkcia type()."
   animácia 'Každá hodnota má typ'
   príklad 'Aký je to typ?'

4. výklad "Základné operátory
   Aritmetické operátory (+, -, *, /), spájanie textových reťazcov."
   animácia 'Operátory s číslami a s textom'
   príklady 'Delenie', 'Plus s textom'
   povinné úlohy Ú2 a Ú3 (Ú2 sa pýta aj na typ 7 / 7, preto až po operátoroch)

5. výklad "Výstup údajov – print()
   Výpis textu, hodnôt premenných a výsledkov výpočtov."
   animácia 'Čo vypíše print()', príklad 'Ktorý riadok skončí chybou?'
   výklad "Vstup údajov – input()
   Získavanie údajov od používateľa."
   animácia 'input() čaká na používateľa', príklad 'Sčítanie, ktoré nesčíta'
   povinná úloha Ú5

6. výklad "Konverzia dátových typov
   Prevod vstupu na číslo pomocou int() a float()."
   animácie 'Prevod textu na číslo', 'Z int na float a späť'
   príklad 'int() a desatinné číslo'
   povinná úloha Ú4 (potrebuje int(), preto až tu)

7. výklad "Jednoduché podmienky – if, else
   Porovnávacie operátory, rozhodovanie a odsadenie kódu."
   animácia 'Rázcestie if / else'
   príklady 'Ktorá podmienka platí?', 'Program sa rozhoduje'
   povinné úlohy Ú6, Ú7 a Ú8

8. záver: zopakovanie, 'Poskladaj program', 'Od vstupu k výsledku',
   'Výstupný lístok', test na konci hodiny


### materiál pre prednášku:
<< teraz spustiť 'NÁZOV' >> = v paneli učiteľa stlačte Spustiť pri tomto názve:
- Ú1 – Ú8 sú v boxe Mandatory úlohy. Spustenú úlohu žiaci hneď riešia.
  Ďalší blok začnite, keď väčšina žiakov má spustené úlohy hotové
  (v riadku úlohy: hotovo).
- testy a Hodina sú tlačidlá častí hore v paneli.
- ostatné je v Knižnici aktivít na karte Informatika — prvé programy
  v Pythone (Odhad vlastného výkonu a Výstupný lístok na karte Všeobecné).
  Aktivita ostane žiakom na obrazovke, kým nestlačíte Ukončiť aktivitu.
  Pri otázkach so správnou odpoveďou pred tým stlačte Zverejniť výsledky
  triede (žiaci uvidia správnu odpoveď). Pri otvorenej otázke Čo je
  algoritmus? a pri praktickej úlohe Program sa rozhoduje žiaci napíšu
  krátku odpoveď; v paneli ju uvidíte cez Zobraziť odpovede.

kód v rámčeku = napíšte na tabuľu alebo ukážte v IDLE

1. Základné pojmy a prostredie Python

po vstupnom teste:
<< teraz spustiť 'Hodina' >>

Program je postup – algoritmus – zapísaný tak, aby mu rozumel počítač.
Každý program dostane vstup, spracuje ho a vráti výstup: kalkulačka
dostane 7 + 6 a vráti 13.

<< teraz spustiť 'Čo je program' >>

Algoritmus je presný postup krokov, ktorý vyrieši úlohu. Každý krok je
jasný a postup sa po konečnom počte krokov skončí. Algoritmom je recept
aj postup, ako nájsť najväčšie z niekoľkých čísel.

<< teraz spustiť 'Algoritmus: najväčšie číslo' >>

Python číta program zhora nadol a vykonáva riadok po riadku. Musí byť
napísaný presne podľa pravidiel jazyka; týmto pravidlám hovoríme syntax.
Keď syntax nesedí, Python program vôbec nespustí a ohlási chybu.

```python
print("Ahoj")    # správne: vypíše Ahoj
print("Ahoj"     # chýba zátvorka: chyba syntaxe (SyntaxError), program sa nespustí
```

Program píšeme v editore a potom ho spustíme. Editor IDLE sa nainštaluje
spolu s Pythonom: File → New File otvorí nové okno, do neho napíšeme
program, uložíme ho (súbor s príponou .py) a spustíme cez Run → Run
Module alebo klávesom F5. Čo program vypíše, sa ukáže v okne Shell.
V praxi sa používajú aj modernejšie vývojové prostredia (IDE), napríklad
PyCharm alebo Visual Studio Code: farebne zvýraznia kód, napovedajú
a chyby podčiarknu ešte pred spustením. Postup je všade rovnaký:
napísať → spustiť → pozrieť výstup.

<< teraz spustiť 'Čo je algoritmus?' >>

2. Premenné

Premenná je pomenované miesto, kam si program uloží hodnotu. Hodnotu do
nej vložíme priradením. Znak „rovná sa“ tu neznamená rovnicu ako v
matematike, ale príkaz: vypočítaj pravú stranu a výsledok ulož do
premennej vľavo.

ťahák – vytváranie premenných, priradenie a zmena hodnoty:
```python
body = 10          # premenná vznikne pri prvom priradení, typ sa nepíše
body = body + 5    # najprv pravá strana: 10 + 5 = 15, potom sa 15 uloží do body
skore = body       # do skore sa skopíruje hodnota 15
body = 0           # body je 0, skore ostane 15 – premenné nie sú prepojené
```
názov premennej: písmená, číslice a _, nezačína číslicou, bez medzier,
nesmie to byť slovo jazyka (if, else); body a Body sú dve rôzne premenné

<< teraz spustiť 'Priradenie krok za krokom' >>

Pozrite sa, čo sa deje v pamäti, keď jedna premenná dostane hodnotu
druhej.

<< teraz spustiť 'Premenná si pamätá hodnotu' >>

<< teraz spustiť 'Koľko je x?' >>

Správne je 19: x je najprv 7, potom 7 · 3 = 21 a nakoniec 21 − 2 = 19.

<< teraz spustiť 'Ktorý názov premennej je zlý?' >>

Správne je 2vek: názov premennej nesmie začínať číslicou.

<< teraz spustiť 'Odhad vlastného výkonu' >>

<< teraz spustiť 'Ú1' >>

3. Základné dátové typy

Každá hodnota má typ. Dnes budeme potrebovať štyri. Celé číslo, int,
napríklad 42. Desatinné číslo, float, napríklad 1.5 – pozor, v Pythone sa
píše desatinná bodka, nie čiarka. Text (textový reťazec), str, je
čokoľvek v úvodzovkách, napríklad "Ahoj". A logická hodnota, bool, má
len dve možnosti: True a False, teda pravda a nepravda. True alebo False
je aj výsledok porovnania: 10 < 4 je False.

Typ zistíme funkciou type. Typ premennej sa nepíše, Python ho určí sám
podľa hodnoty.

```python
print(type(42))       # <class 'int'>
print(type(1.5))      # <class 'float'>
print(type("Ahoj"))   # <class 'str'>
print(type(True))     # <class 'bool'>
```

<< teraz spustiť 'Každá hodnota má typ' >>

Skúste, či rozlíšite text od čísla.

<< teraz spustiť 'Aký je to typ?' >>

Správne je str. Úvodzovky rozhodujú: "3.14" vyzerá ako číslo, ale pre
Python je to text.

4. Základné operátory

Aritmetické operátory: plus, mínus, krát sa píše hviezdičkou
a delenie lomkou. Plus vie aj spájať texty (spájanie textových
reťazcov): "Dobrý" + " deň" dá "Dobrý deň". A text krát celé číslo
text zopakuje: "ha" * 3 dá "hahaha".

<< teraz spustiť 'Operátory s číslami a s textom' >>

Pri delení je jedna zvláštnosť. Skúste ju odhadnúť.

<< teraz spustiť 'Delenie' >>

Správne je 3.5. Lomka dáva v Pythone vždy desatinné číslo, typ
float – aj 8 / 4 je 2.0, nie 2.

Čo sa stane, keď sú v úvodzovkách číslice?

<< teraz spustiť 'Plus s textom' >>

Správne je 22: v úvodzovkách sú to texty a + ich spojí. Ten istý
operátor robí s textami niečo iné ako s číslami: čísla sčíta, texty
spojí. Text a číslo sa ním spojiť nedajú – Python ohlási chybu
TypeError.

```python
print(7 + 2)          # 9
print("ab" + "cd")    # abcd
print("ab" * 2)       # abab
print("ab" + 5)       # chyba TypeError
```

<< teraz spustiť 'Ú2' >>

<< teraz spustiť 'Ú3' >>

5. Výstup a vstup

Funkcia print vypíše na obrazovku text, hodnoty premenných aj výsledky
výpočtov. Ak jej dáme viac vecí oddelených čiarkou, vypíše ich vedľa
seba a medzi ne vloží medzeru. Čiarka v print funguje pre texty aj
čísla, takže pri nej typy neriešime.

```python
meno = "Peter"
print("Ahoj", meno)           # Ahoj Peter
print("Ahoj" + meno)          # AhojPeter   (+ spojí bez medzery)
print("Výsledok:", 2 * 21)    # Výsledok: 42
```

<< teraz spustiť 'Čo vypíše print()' >>

Skúste rozoznať príkaz, ktorý skončí chybou.

<< teraz spustiť 'Ktorý riadok skončí chybou?' >>

Správne je print("Skóre: " + 7): text a číslo sa cez + spojiť nedajú.
Číslo sa dá k textu pripojiť cez + až vtedy, keď ho funkciou str()
prevedieme na text: print("Skóre: " + str(7)) vypíše Skóre: 7.

Funkcia input získa údaj od používateľa. Vypíše výzvu, počká, kým
používateľ niečo napíše a stlačí Enter, a napísané vráti. Pozor na jednu
vec: input vždy vráti text, aj keď používateľ napíše číslo.

<< teraz spustiť 'input() čaká na používateľa' >>

Pozrite sa, čo to spraví v programe, ktorý má sčítať dve čísla.

<< teraz spustiť 'Sčítanie, ktoré nesčíta' >>

Správne je 76. Program nesčítal, ale spojil dva texty: "7" + "6" je
"76". Ako to opraviť, ukáže ďalší blok.

<< teraz spustiť 'Ú5' >>

6. Konverzia dátových typov
Prevod vstupu na číslo pomocou int() a float().

Program, ktorý nesčítal, opravíme prevodom typu (konverziou). Funkcia
int prevedie text na celé číslo, funkcia float na desatinné číslo.
Najčastejšie ich píšeme rovno okolo input.

<< teraz spustiť 'Prevod textu na číslo' >>

```python
vek = int(input("Vek: "))          # celé číslo
vaha = float(input("Váha: "))      # desatinné číslo
```

Kedy int a kedy float? Ak môže byť vstup desatinný – cena, váha, teplota
– použijeme float. Ak ide o počet kusov alebo vek v rokoch, stačí int.
Keby používateľ do int napísal 3.7, program skončí chybou ValueError.

Prevádzať sa dá aj medzi číslami navzájom.

<< teraz spustiť 'Z int na float a späť' >>

<< teraz spustiť 'int() a desatinné číslo' >>

Správne je 4: int desatinnú časť odsekne, nezaokrúhľuje, preto
int(4.6) je 4 a int(7.9) je 7. Naopak float(7) je 7.0. A str(7) urobí
z čísla text "7".

<< teraz spustiť 'Ú4' >>

7. Jednoduché podmienky – if, else
Porovnávacie operátory, rozhodovanie a odsadenie kódu.

Doteraz program vykonal vždy všetky riadky. Podmienka mu dovolí
rozhodnúť sa. Za slovo if napíšeme porovnanie, za ním dvojbodku a na
ďalšie riadky odsadené príkazy, ktoré sa vykonajú, len ak porovnanie
platí. Za else s dvojbodkou nasledujú príkazy pre opačný prípad.

```python
teplota = float(input("Teplota: "))
if teplota < 0:
    print("Mrzne.")
else:
    print("Nemrzne.")
print("Hotovo.")
```

porovnávacie operátory: <  >  <=  >=  == (rovná sa)  != (nerovná sa);
výsledok porovnania je True alebo False. Odsadené riadky pod if a pod
else sú dve vetvy programu a vykoná sa vždy len jedna z nich.

Odsadenie – štyri medzery – nie je ozdoba. Podľa neho Python vie, ktoré
riadky patria pod if a ktoré pod else. Riadok print("Hotovo.") nie je
odsadený, preto sa vykoná vždy. A pozor: jedno rovná sa je priradenie,
dve rovná sa sú porovnanie.

<< teraz spustiť 'Rázcestie if / else' >>

<< teraz spustiť 'Ktorá podmienka platí?' >>

Správne je skore >= 100. Pri skore 100 platí, lebo „väčšie alebo
rovné“ zahŕňa aj rovnosť; skore > 100 neplatí.

Teraz si pozrite, ktoré riadky programu sa naozaj vykonajú pri dvoch
rôznych vstupoch.

<< teraz spustiť 'Program sa rozhoduje' >>

<< teraz spustiť 'Ú6' >>

<< teraz spustiť 'Ú7' >>

<< teraz spustiť 'Ú8' >>

8. Záver a zopakovanie
zopakovať dôležité momenty z hodiny + spustiť animácie alebo
úlohy, ktoré ešte zostali v paneli.

dôležité momenty:
- priradenie nie je rovnica: vypočíta pravú stranu a výsledok uloží
  do premennej vľavo
- + čísla sčíta a texty spojí; / dáva vždy desatinné číslo
- input vždy vráti text; ak s ním chceme počítať, prevedieme ho
  funkciou int alebo float
- za if a else patrí dvojbodka a príkazy, ktoré k nim patria, musia
  byť odsadené

<< teraz spustiť 'Poskladaj program' >>

Správne poradie: načítanie teploty, if t > 30:, odsadený
print("Je horúco."), else:, odsadený print("Nie je horúco.").

<< teraz spustiť 'Od vstupu k výsledku' >>

Správne poradie: input() vypíše výzvu a počká, používateľ napíše 1.8
a stlačí Enter, input() vráti text "1.8", float() ho prevedie na číslo
1.8, číslo sa uloží do premennej vyska, print vypíše 180.0.

ak zostane čas, ukázať základy práce s IDLE, ako písať programy
v Pythone, ako ich spúšťať atď.:
1. spustiť IDLE, File → New File
2. napísať program s teplotou z bloku 7
3. uložiť (File → Save, súbor .py) a spustiť klávesom F5 (Run → Run Module)
4. v okne Shell zadať teplotu, napríklad -3, a pozrieť výstup
5. zmazať dvojbodku za if a znova F5: Python program nespustí a ohlási
   chybu syntaxe

<< teraz spustiť 'Výstupný lístok' >>

<< teraz spustiť 'Test na konci hodiny (I1-T3)' >>


### zaujímavé príklady, ktoré treba prebrať
všetko, čo je na paneli učiteľa v predmete (animácie, krátke otvorené
otázky, krátke úlohy, interaktívne úlohy), v poradí, v akom idú:

| blok | názov na paneli | typ | čo ukazuje / správna odpoveď |
|---|---|---|---|
| 1 | Čo je program | animácia | vstup → program → výstup: kalkulačka, navigácia, program v Pythone |
| 1 | Algoritmus: najväčšie číslo | animácia | čísla 7, 3, 9, 4 krok za krokom → 9 |
| 1 | Čo je algoritmus? | reflexia (otvorená otázka) | vlastnými slovami a jeden príklad z bežného života |
| 2 | Priradenie krok za krokom | animácia | body = 10, body = body + 5 → 15 |
| 2 | Premenná si pamätá hodnotu | animácia | x = 3, y = x, x = x + 6 → vypíše 9 3 |
| 2 | Koľko je x? | predpoveď | 19 |
| 2 | Ktorý názov premennej je zlý? | rýchla otázka | 2vek |
| 2 | Odhad vlastného výkonu (karta Všeobecné) | predpoveď | koľko z 8 úloh podľa seba vyriešia; výsledky nezverejňujte |
| 3 | Každá hodnota má typ | animácia | int, float, str, bool a funkcia type() |
| 3 | Aký je to typ? | rýchla otázka | str |
| 4 | Operátory s číslami a s textom | animácia | + - * s číslami, + a * s textom |
| 4 | Delenie | rýchla otázka | 3.5 |
| 4 | Plus s textom | predpoveď | 22 |
| 5 | Čo vypíše print() | animácia | čiarka vloží medzeru, + spojí bez medzery |
| 5 | Ktorý riadok skončí chybou? | rýchla otázka | print("Skóre: " + 7) |
| 5 | input() čaká na používateľa | animácia | input vráti vždy text (str), aj číslo |
| 5 | Sčítanie, ktoré nesčíta | predpoveď | 76 |
| 6 | Prevod textu na číslo | animácia | int(input()) → 7 + 6 = 13 |
| 6 | Z int na float a späť | animácia | float(7) je 7.0, int(7.9) je 7 |
| 6 | int() a desatinné číslo | rýchla otázka | 4 |
| 7 | Rázcestie if / else | animácia | program ide len jednou vetvou; odsadenie určuje vetvu |
| 7 | Ktorá podmienka platí? | rýchla otázka | skore >= 100 |
| 7 | Program sa rozhoduje | praktická úloha | pri vstupe 21 vypíše „Batéria vydrží.“ a „Koniec“; keby bolo v podmienke baterka < 20, pri vstupe 20 by namiesto „Nabi si mobil.“ vypísal „Batéria vydrží.“ |
| 8 | Poskladaj program | zoraď kroky | t = float(input(...)), if t > 30:, odsadený print, else:, odsadený print |
| 8 | Od vstupu k výsledku | zoraď kroky | výzva → používateľ píše 1.8 → input vráti text "1.8" → float → uloží do vyska → vypíše 180.0 |
| 8 | Výstupný lístok (karta Všeobecné) | reflexia | čo by vedeli vysvetliť a čo im nie je jasné |
