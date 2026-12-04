YouTube Video Toolkit v4.3.27 — Windows setup

1. Close existing Toolkit windows and keep your previous installation.
   Extract YouTube_Video_Toolkit_v4.3.27.zip into a new folder. Open the
   YouTube_Video_Toolkit directory containing launch.bat.

2. Install 64-bit Python 3.12 for Windows. From Command Prompt inside the
   extracted directory, install the Toolkit dependencies:

     py -3.12-64 -m pip install -r requirements.txt

   launch.bat and install_heif_support.bat select 64-bit Python 3.12.
   They try the Python launcher, then a matching python.exe on PATH.
   For a specific interpreter, set its full path in the same Command
   Prompt before installing or launching:

     set "TOOLKIT_PYTHON=C:\Path\To\Python312\python.exe"
     "%TOOLKIT_PYTHON%" -m pip install -r requirements.txt
     launch.bat

   Run install_heif_support.bat with the same selection if you need to
   repair HEIF/HEIC support.

3. Double-click launch.bat or run it from Command Prompt. The window
   title shows YouTube Video Toolkit v4.3.27. Check Running from:
   to confirm you opened the intended installation. If dependency
   setup failed, run the exact Python install command printed by
   launch.bat.

4. Open Settings. Set your trip source and optional movie output folder.
   Point the Toolkit to FFmpeg and FFprobe if they are not already on
   PATH. Confirm your intended settings, then click Save and Close.
   Your previous per-user settings are stored separately from the
   installation under %APPDATA%\YouTubeVideoToolkit.

5. Open USER_GUIDE.md for the movie, metadata, and upload walkthroughs.
   A local model and YouTube authorization are optional for making movies.
   Keep OAuth tokens and client secrets private.

To return to the previous version, close the new Toolkit and launch
from the previous installation folder. Keep a backup of per-user
settings and project metadata before an upgrade that may migrate them.
