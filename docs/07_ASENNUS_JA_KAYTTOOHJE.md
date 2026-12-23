# 7. Asennus- ja käyttöohje (suomeksi)

## 7.1 Mitä tarvitset
* Android-puhelin, Android 8.0 tai uudempi.
* (Suositus) GitHub-tili ennustesyötteen ilmaista ajastettua laskentaa varten.
* (Valinnainen, ilmainen) Fingridin avoimen datan API-avain ja ENTSO-E:n token – parantavat ennusteen lähtötietoja.

Sovellus toimii myös ilman ennustesyötettä: silloin se näyttää vain julkaistut pörssihinnat.

## 7.2 Ennustesyötteen käyttöönotto (kertaluonteinen, ~15 min)
1. Luo GitHubiin uusi repositorio ja kopioi sinne tämän projektin sisältö (kansiot `python/`, `android/`, `.github/`).
2. *Settings → Pages*: valitse lähteeksi **GitHub Actions**.
3. *Settings → Secrets and variables → Actions*: lisää halutessasi `FINGRID_API_KEY` (rekisteröidy osoitteessa data.fingrid.fi → Developer portal → Open Data starter) ja `ENTSOE_TOKEN` (rekisteröidy transparency.entsoe.eu ja lähetä sähköposti transparency@entsoe.eu, aihe "Restful API access").
4. *Actions → validate → Run workflow* (historiallinen validointi, kestää 1–3 h). Tulokset tallentuvat ja niitä käytetään luottamustasoihin ja selityksiin.
5. *Actions → forecast → Run workflow*. Valmistuttuaan ennuste löytyy osoitteesta `https://<käyttäjä>.github.io/<repo>/forecast.json`. Työ ajetaan sen jälkeen automaattisesti useita kertoja päivässä.

## 7.3 Sovelluksen asentaminen
* **APK GitHub Actionsista:** *Actions → android → Run workflow* → avaa valmis ajo → lataa artefakti `apk` → siirrä `app-release.apk` puhelimeen → salli asennus tuntemattomista lähteistä → asenna.
* **Android Studio:** avaa kansio `android/`, odota Gradle-synkronointia, liitä puhelin USB:llä (kehittäjäasetukset + USB-vianetsintä) ja paina *Run*.

## 7.4 Ensimmäinen käynnistys
Avaa **Asetukset** ja liitä kenttään *Ennustesyötteen osoite* yllä saatu `forecast.json`-osoite → *Tallenna*.

## 7.5 Näkymät
| Näkymä | Sisältö |
|---|---|
| **Etusivu** | hinta nyt (vartti), tulevat hinnat kaaviona, päivien keskihinnat, halvimmat ja kalleimmat tunnin jaksot, ennusteen epävarmuus päivittäin, viimeisin päivitys |
| **Kaavio** | historia 0–7 pv + ennuste; nipistä = zoomaa, vedä = siirrä, napauta = vartin tiedot (hinta, ennusteväli, luottamus, markkinatilanne) |
| **Selitys** | ennusteeseen eniten vaikuttavat *validoidut* tekijät (esim. tuulivoima, lämpötila, ydinvoiman vajaus) |
| **Tarkkuus** | mallin versio, toteutunut tarkkuus arkistoiduista ennusteista (MAE, RMSE, harha, välin kattavuus), historiallinen validointi, ennuste vs. toteutunut |
| **Asetukset** | ennusteen pituus, historian pituus, automaattipäivitys, yksikkö c/kWh tai €/MWh, ALV, marginaali, sähkövero, siirto, tietolähteiden tila, diagnostiikkaloki |

## 7.6 Värit ja merkinnät
* **Sininen yhtenäinen viiva / "JULKAISTU"** = Nord Poolin day-ahead-huutokaupan julkaistu hinta.
* **Oranssi katkoviiva / "ENNUSTE"** = mallin ennuste; varjostettu alue = ennusteväli (oletus 90 %: noin 9/10 toteutuneesta hinnasta osuu välille, validoinnissa mitattu).
* Ennuste korvautuu automaattisesti julkaistulla hinnalla heti kun hinnat julkaistaan (yleensä noin klo 14 Suomen aikaa).
* **Luottamus hyvä/kohtalainen/heikko** perustuu ennustevälin leveyteen validointijakson jakaumaan verrattuna; poikkeuksellinen markkinatilanne (esim. suuri ydinvoimavajaus + siirtorajoitus) merkitään aina heikoksi.

## 7.7 Hinnat ja verot
* Oletuksena näytetään **pörssihinta** sis. ALV 25,5 % (negatiivisiin hintoihin ei lisätä ALV:tä).
* *Arvioitu kuluttajahinta* näytetään erikseen, jos kytket sen päälle: pörssihinta + myyjän marginaali + sähkövero (oletus 2,325 c/kWh ALV 0, veroluokka I 1.4.2026 alkaen, sis. huoltovarmuusmaksun) + valinnainen siirron energiamaksu, kaikki + ALV. Tarkista omat sopimushintasi; perusmaksut eivät sisälly.

## 7.8 Vianetsintä
* *"Ennusteen osoitetta ei ole asetettu"* → katso 7.4.
* *"Ennuste on vanhentunut"* → tarkista GitHub Actions -ajot (forecast).
* *"Luotettavuus heikentynyt"* → jokin lähtötietolähde puuttui; puuttuvat lähteet näkyvät Selitys-näkymän lopussa.
* Ilman verkkoyhteyttä sovellus näyttää viimeksi tallennetut tiedot.
