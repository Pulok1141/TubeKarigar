; One file, one double-click: TubeKarigar with its own Python and everything it needs.
; Built on GitHub by .github/workflows/windows-app.yml from the folder build\app.
#define Version GetEnv("VERSION")

[Setup]
AppId={{5E1B1F1C-6B0E-4C57-9C0B-7A3B0D6E1141}
AppName=TubeKarigar
AppVersion={#Version}
AppPublisher=Mahmudul Hasan Pulok
AppPublisherURL=https://github.com/Pulok1141/TubeKarigar
AppSupportURL=https://github.com/Pulok1141/TubeKarigar/issues
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\TubeKarigar
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableWelcomePage=yes
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableFinishedPage=yes
CloseApplications=force
WizardStyle=modern
SetupIconFile=..\..\assets\tubekarigar.ico
UninstallDisplayIcon={app}\assets\tubekarigar.ico
; the paths below, and the icon above, start at SourceDir
SourceDir=..\build\app
OutputDir=..\..
OutputBaseFilename=TubeKarigar-Setup
Compression=lzma2/max
SolidCompression=yes

[InstallDelete]
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\tubekarigar"

[Files]
Source: "*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\TubeKarigar"; Filename: "{app}\runtime\python.exe"; Parameters: "-X utf8 -m tubekarigar"; WorkingDir: "{app}"; IconFilename: "{app}\assets\tubekarigar.ico"; Flags: runminimized
Name: "{autodesktop}\TubeKarigar"; Filename: "{app}\runtime\python.exe"; Parameters: "-X utf8 -m tubekarigar"; WorkingDir: "{app}"; IconFilename: "{app}\assets\tubekarigar.ico"; Flags: runminimized

[Run]
Filename: "{app}\runtime\python.exe"; Parameters: "-X utf8 -m tubekarigar"; WorkingDir: "{app}"; Flags: nowait runminimized skipifsilent

; Videos, settings and keys in {app}\data stay on the computer.
[UninstallDelete]
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\tubekarigar"
