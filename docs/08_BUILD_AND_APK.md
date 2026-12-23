# 8. Build instructions and APK status

## 8.1 Status (honest)
| Item | Status |
|---|---|
| Python engine | **executed and tested** in the build environment (21 unit/integration tests pass; full validation run completed on synthetic data) |
| Python engine on live data | **not executed** – the build environment had no internet access. Run `python -m spotforecast check-sources` and `validate --data live` on a networked machine |
| Android source | complete project, **not compiled** – the build environment has no JDK/Android SDK and no network to download Gradle dependencies |
| Installable APK | **not produced here**. Produced reproducibly by the included GitHub Actions workflow `android.yml` or by Android Studio (below). Compilation errors, if any, will surface in that first build |
| Desktop viewer (Tkinter) | written, not executed (no Tk in the build environment) |
| SARIMAX benchmark | written, not executed (statsmodels unavailable) |

## 8.2 Build the APK – GitHub Actions (no local tools needed)
Push the repository → *Actions → android → Run workflow* → download artifact `apk`.
The workflow installs JDK 17 and Gradle 8.11.1, runs the JVM unit tests and builds
`app-debug.apk` and `app-release.apk` (release is signed with the debug key so it installs on a
personal phone; use your own keystore for distribution).

## 8.3 Build locally
```bash
# JDK 17 and Android SDK (platform 35, build-tools 35) installed; ANDROID_HOME set
cd android
gradle wrapper --gradle-version 8.11.1     # once: creates gradlew + wrapper jar
./gradlew testDebugUnitTest assembleRelease
adb install app/build/outputs/apk/release/app-release.apk
```
Or open `android/` in Android Studio (Ladybug or newer) and press *Run*.

## 8.4 Run the engine locally
```bash
cd python
pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m spotforecast check-sources
export FINGRID_API_KEY=...  ENTSOE_TOKEN=...        # optional
python -m spotforecast validate --data live --out ../site/validation
python -m spotforecast forecast --out ../site/forecast.json --archive ../site/archive --results ../site/validation --csv ennusteet.csv
python -m spotforecast demo --out demo/forecast.json   # offline, synthetic
```
