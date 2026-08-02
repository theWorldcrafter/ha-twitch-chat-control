# Twitch Chat & Channel Points Control für Home Assistant

Custom Home-Assistant-Integration, die sich mit Twitch-Chat und Twitch
Channel-Point-Redemptions verbindet und dafür Events auf dem Home-Assistant
Event-Bus feuert. Damit lassen sich ganz normale HA-Automatisierungen bauen,
die auf Chat-Befehle oder eingelöste Kanalpunkte-Belohnungen reagieren –
z. B. "!licht an" im Chat schaltet ein Licht, oder das Einlösen der Belohnung
"Werf Popcorn" löst eine Szene aus.

## Features

- Verbindung zum Twitch-Chat per IRC-over-WebSocket (kein externer Bot nötig)
- Verbindung zu Twitch EventSub per WebSocket für Channel-Point-Redemptions
  (kein öffentlich erreichbarer Webhook-Endpunkt nötig)
- Feuert HA-Events:
  - `twitch_chat_control_command` – bei Chat-Nachrichten mit Befehlspräfix (z. B. `!licht an`)
  - `twitch_chat_control_message` – bei jeder Chat-Nachricht
  - `twitch_chat_control_reward_redeemed` – bei jeder Kanalpunkte-Einlösung
- Service `twitch_chat_control.send_message`, um Nachrichten zurück in den Chat zu senden
- Automatischer Token-Refresh im Hintergrund
- Setup komplett über die HA-UI (Device-Code-Flow, kein Redirect-URI nötig)

## Installation

### Über HACS (empfohlen)

1. HACS → Integrationen → Menü (⋮) → "Benutzerdefinierte Repositories"
2. Dieses Repository als "Integration" hinzufügen
3. "Twitch Chat & Channel Points Control" installieren
4. Home Assistant neu starten

### Manuell

Den Ordner `custom_components/twitch_chat_control` in das
`custom_components`-Verzeichnis deiner HA-Konfiguration kopieren und Home
Assistant neu starten.

## Twitch-App einrichten

1. Auf https://dev.twitch.tv/console/apps eine neue Anwendung anlegen
2. Als **OAuth Redirect URL** kann ein beliebiger Platzhalter eingetragen
   werden (z. B. `https://localhost`), da der Device-Code-Flow keinen
   Redirect verwendet
3. **Category**: z. B. "Application Integration"
4. **Client Type**:
   - "Public" → kein Client Secret nötig (empfohlen, einfacher)
   - "Confidential" → Client Secret wird beim Refresh mitgesendet
5. Client-ID (und ggf. Secret) notieren

## Einrichtung in Home Assistant

1. Einstellungen → Geräte & Dienste → Integration hinzufügen → "Twitch Chat & Channel Points Control"
2. Client-ID, optional Client-Secret und den Login-Namen deines Kanals eingeben
3. Home Assistant zeigt einen Code und einen Link (twitch.tv/activate) an –
   diesen im Browser öffnen und den Code eingeben, um den Zugriff zu erlauben
   (mit dem Account, der Chat-Bot **und** Broadcaster ist – i. d. R. dein
   eigener Streamer-Account)
4. Nach der Bestätigung wird die Integration automatisch fertig eingerichtet

Über die Optionen der Integration lässt sich das Chat-Befehlspräfix ändern
(Standard: `!`).

## Beispiel-Automatisierungen

### Chat-Befehl schaltet ein Licht

```yaml
alias: "Twitch: Licht per Chat-Befehl"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
    event_data:
      command: licht
condition: []
action:
  - choose:
      - conditions:
          - condition: template
            value_template: "{{ trigger.event.data.args[0] | default('') == 'an' }}"
        sequence:
          - action: light.turn_on
            target:
              entity_id: light.wohnzimmer
      - conditions:
          - condition: template
            value_template: "{{ trigger.event.data.args[0] | default('') == 'aus' }}"
        sequence:
          - action: light.turn_off
            target:
              entity_id: light.wohnzimmer
mode: queued
```

Im Chat schreibt der Zuschauer dann z. B. `!licht an` oder `!licht aus`.

### Channel-Points-Belohnung löst eine Szene aus

```yaml
alias: "Twitch: Belohnung 'Chaos-Modus' aktiviert Szene"
trigger:
  - platform: event
    event_type: twitch_chat_control_reward_redeemed
    event_data:
      reward_title: "Chaos-Modus"
condition: []
action:
  - action: scene.turn_on
    target:
      entity_id: scene.chaos_modus
  - action: twitch_chat_control.send_message
    data:
      message: "{{ trigger.event.data.user }} hat den Chaos-Modus aktiviert! 🎉"
mode: queued
```

### Alle verfügbaren Event-Daten

`twitch_chat_control_command` / `twitch_chat_control_message`:

```yaml
user: DisplayName
user_login: displayname
user_id: "12345678"
message: "!licht an"
command: licht        # nur bei _command
args: ["an"]           # nur bei _command
entry_id: "..."
```

`twitch_chat_control_reward_redeemed`:

```yaml
user: DisplayName
user_login: displayname
user_id: "12345678"
reward_id: "..."
reward_title: "Chaos-Modus"
reward_cost: 500
user_input: ""          # Freitext, falls die Belohnung eine Eingabe erfordert
status: unfulfilled
redeemed_at: "2026-08-02T12:34:56Z"
entry_id: "..."
```

## Weitere Anwendungsbeispiele

### HA-Zustände im Chat ausgeben

`!temperatur` antwortet mit dem aktuellen Sensorwert:

```yaml
alias: "Twitch: Temperatur ausgeben"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
    event_data:
      command: temperatur
condition: []
action:
  - action: twitch_chat_control.send_message
    data:
      message: >-
        {{ trigger.event.data.user }}, aktuelle Temperatur:
        {{ states('sensor.wohnzimmer_temperatur') }} °C
mode: queued
```

`!status` kombiniert mehrere Entitäten in einer Antwort:

```yaml
alias: "Twitch: Status ausgeben"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
    event_data:
      command: status
condition: []
action:
  - action: twitch_chat_control.send_message
    data:
      message: >-
        Licht: {{ states('light.wohnzimmer') }} | Temp:
        {{ states('sensor.wohnzimmer_temperatur') }}°C | Tür:
        {{ states('binary_sensor.haustuer') }}
mode: queued
```

### Mehrere Befehle in einer Automation bündeln (Router-Pattern)

Statt für jeden Befehl eine eigene Automation anzulegen, lässt sich ein
"Router" bauen, der auf alle `twitch_chat_control_command`-Events hört und
per `command` verzweigt:

```yaml
alias: "Twitch: Befehls-Router"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
condition: []
action:
  - choose:
      - conditions:
          - condition: template
            value_template: "{{ trigger.event.data.command == 'licht' }}"
        sequence:
          - action: light.toggle
            target:
              entity_id: light.wohnzimmer
      - conditions:
          - condition: template
            value_template: "{{ trigger.event.data.command == 'musik' }}"
        sequence:
          - action: media_player.media_play_pause
            target:
              entity_id: media_player.wohnzimmer
      - conditions:
          - condition: template
            value_template: "{{ trigger.event.data.command == 'ping' }}"
        sequence:
          - action: twitch_chat_control.send_message
            data:
              message: "Pong, {{ trigger.event.data.user }}!"
mode: queued
```

### Berechtigungsprüfung: nur Mods/Broadcaster dürfen einen Befehl auslösen

Jedes Event enthält das Feld `badges` (Rohwert aus den Twitch-IRC-Tags, z. B.
`broadcaster/1,moderator/1`). Damit lassen sich sensible Befehle (z. B. eine
Tür entriegeln) auf bestimmte Rollen einschränken:

```yaml
alias: "Twitch: Tür entriegeln (nur Mods/Broadcaster)"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
    event_data:
      command: entriegeln
condition:
  - condition: template
    value_template: >-
      {{ 'broadcaster' in trigger.event.data.badges
         or 'moderator' in trigger.event.data.badges }}
action:
  - action: lock.unlock
    target:
      entity_id: lock.haustuer
  - action: twitch_chat_control.send_message
    data:
      message: "Tür wurde von {{ trigger.event.data.user }} entriegelt."
mode: queued
```

### Cooldown / Missbrauchsschutz für einen Befehl

Um zu verhindern, dass ein Befehl im Sekundentakt gespammt wird (z. B. eine
smarte Kaffeemaschine), hilft ein `input_boolean`-Helfer als Sperre
(**Einstellungen → Geräte & Dienste → Helfer → Ein/Aus-Schalter**, z. B.
`input_boolean.kaffee_cooldown`):

```yaml
alias: "Twitch: Kaffee bestellen (mit Cooldown)"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
    event_data:
      command: kaffee
condition:
  - condition: state
    entity_id: input_boolean.kaffee_cooldown
    state: "off"
action:
  - action: input_boolean.turn_on
    target:
      entity_id: input_boolean.kaffee_cooldown
  - action: switch.turn_on
    target:
      entity_id: switch.kaffeemaschine
  - action: twitch_chat_control.send_message
    data:
      message: "Kaffee wird gebrüht! ☕ (nächste Bestellung erst in 10 Minuten möglich)"
  - delay:
      minutes: 10
  - action: input_boolean.turn_off
    target:
      entity_id: input_boolean.kaffee_cooldown
mode: single
```

### Sprachausgabe bei einer Kanalpunkte-Einlösung mit Freitext

Belohnungen mit aktivierter Texteingabe (z. B. "Sag etwas zum Stream") lassen
sich per TTS im Raum vorlesen (Entity-IDs an die eigene TTS-Engine anpassen,
z. B. Piper, Google Translate, Cloud):

```yaml
alias: "Twitch: TTS bei Sprachnachricht-Belohnung"
trigger:
  - platform: event
    event_type: twitch_chat_control_reward_redeemed
    event_data:
      reward_title: "Sag etwas zum Stream"
condition: []
action:
  - action: tts.speak
    target:
      entity_id: tts.piper
    data:
      media_player_entity_id: media_player.wohnzimmer_lautsprecher
      message: >-
        {{ trigger.event.data.user }} sagt: {{ trigger.event.data.user_input }}
mode: queued
```

### Push-Benachrichtigung bei einer teuren Belohnung

```yaml
alias: "Twitch: Benachrichtigung bei teurer Belohnung"
trigger:
  - platform: event
    event_type: twitch_chat_control_reward_redeemed
condition:
  - condition: template
    value_template: "{{ trigger.event.data.reward_cost | int >= 5000 }}"
action:
  - action: notify.mobile_app_dein_handy
    data:
      title: "Große Belohnung eingelöst!"
      message: >-
        {{ trigger.event.data.user }} hat "{{ trigger.event.data.reward_title }}"
        für {{ trigger.event.data.reward_cost }} Punkte eingelöst.
mode: queued
```

### Kamera-Schnappschuss per Chat-Befehl

```yaml
alias: "Twitch: Kamera-Schnappschuss"
trigger:
  - platform: event
    event_type: twitch_chat_control_command
    event_data:
      command: snapshot
condition: []
action:
  - action: camera.snapshot
    target:
      entity_id: camera.werkstatt
    data:
      filename: "/config/www/twitch_snapshot.jpg"
  - action: twitch_chat_control.send_message
    data:
      message: "Schnappschuss gemacht, {{ trigger.event.data.user }}! 📸"
mode: queued
```

Diese Beispiele lassen sich beliebig kombinieren – jedes Event
(`twitch_chat_control_command`, `twitch_chat_control_message`,
`twitch_chat_control_reward_redeemed`) kann in beliebig vielen eigenen
Automationen als Trigger verwendet werden.

## Hinweise

- Es wird nur der Chat-Account/Broadcaster-Account benötigt, mit dem der
  Device-Code-Flow bestätigt wird; ein separater Bot-Account ist nicht
  zwingend erforderlich, kann aber verwendet werden, sofern dieser auch
  Broadcaster-Rechte für die Channel-Points-Abfrage hat.
- Angeforderte Scopes: `chat:read chat:edit channel:read:redemptions`
- Bei abgelaufenem Refresh-Token (z. B. nach Passwort-Änderung oder
  Widerruf des App-Zugriffs bei Twitch) muss die Integration einmal neu
  autorisiert werden (Reauth über die HA-UI).
