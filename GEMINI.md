# GEMINI.md — Indie Atelier Website (`C:\Users\David\_IndieAtelierSite`)

## Cross-Project Permissions, Builds & Publishing (Indie Atelier)
- **Cross-project permissions:** Agents working in any of the 5 Indie Atelier projects (`C:\Users\David\_Aji`, `_Tiradia`, `_SingNote`, `_Guitare`, `_IndieAtelierSite`) are authorized to read, edit, create, and delete files across all 5 projects when requested.
- **Never run `git push` or `git pull`:** They require David's manual authorization (selecting the GitHub account with the mouse) and hang in non-interactive shells. Local `git add`, `git commit`, and `git tag` are fine; always leave `git push` / `git pull` for the user to run manually.
- **Updating the Indie Atelier Website:**
  - Edit site files in `C:\Users\David\_IndieAtelierSite`, then `git add` and `git commit` locally (never run `git push` or `git pull` — let the user push manually).
- **Portable `.exe` & Windows Installer (Desktop Apps):**
  - Portable `.exe`: `.venv_build\Scripts\pyinstaller.exe --noconfirm --clean <spec>` → `dist\<App>\<App>.exe`.
  - Windows Installer: `C:\Users\David\AppData\Local\Programs\Inno Setup 6\ISCC.exe <iss>` → `build\<App>-Setup.exe`.
- **Linux Package (local via WSL `Ubuntu-24.04`):**
  - `wsl -d Ubuntu-24.04` with `pyinstaller --noconfirm --clean --distpath /tmp/<app>_linux_dist --workpath /tmp/<app>_linux_build <spec>` then `tar -czf build/<App>-linux-x64.tar.gz -C /tmp/<app>_linux_dist <App>` (never via GitHub Actions unless explicitly requested).
- **Android APK / Release AAB → Google Play Console (mandatory):**
  - Every release `.aab` build must be followed by publishing it to Google Play Console via `python C:\Users\David\_Aji\scripts\publish_play.py --package <package> --aab <aab_path> --track internal --version-code <VC> --version-name <VN>` (Service Account key: `%USERPROFILE%\.play-console\play-publisher.json`; bump `versionCode` if already used).
