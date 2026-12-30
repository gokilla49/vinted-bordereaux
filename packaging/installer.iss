; Installeur Windows de « Bordereaux & Ventes » (Inno Setup 7)
;
; Compilation (depuis la racine du projet, après PyInstaller) :
;   "C:\Users\<toi>\AppData\Local\Programs\Inno Setup 7\ISCC.exe" packaging\installer.iss
;
; - installation PAR UTILISATEUR, sans droits administrateur ;
; - raccourcis Menu Démarrer et (option) Bureau ;
; - option « démarrer avec Windows » (clé HKCU\...\Run, retirée à la désinstallation) ;
; - data/ (bordereaux, ventes, réglages) n'est jamais touché par une mise à jour ni par la
;   désinstallation : seuls les fichiers du programme sont remplacés.

#define AppName "Bordereaux & Ventes"
#define AppVersion "4.0.1"
#define AppExe "BordereauxVentes.exe"
#define AppId "{{8F3C2B41-6D7A-4E52-9C1D-7A5B2E4F9C10}"

[Setup]
AppId={#AppId}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Bordereaux & Ventes
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=BordereauxVentes-Setup-{#AppVersion}
SetupIconFile=..\static\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no
MinVersion=10.0.19045

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"
Name: "startup"; Description: "Démarrer automatiquement avec Windows"; GroupDescription: "Options :"; Flags: unchecked

[Files]
; data\ est exclu : les données de l'utilisateur ne font jamais partie du programme.
Source: "..\dist\BordereauxVentes\*"; DestDir: "{app}"; Excludes: "data\*,data"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\Désinstaller {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "{#AppName}"; ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\{#AppExe}"; Description: "Lancer {#AppName}"; Flags: nowait postinstall skipifsilent
; Mise à jour lancée depuis l'application (installeur silencieux) : relancer l'application à la fin
Filename: "{app}\{#AppExe}"; Flags: nowait skipifnotsilent

[UninstallDelete]
; uniquement les fichiers produits par PyInstaller ; data/ est conservé volontairement
Type: filesandordirs; Name: "{app}\_internal"
