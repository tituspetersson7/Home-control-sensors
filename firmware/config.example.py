# Copy to config.py (same folder / /lib on the device) and fill in.
# config.py is in .gitignore: never commit real credentials.
NODE_ID = 'ground-hall-ambient'   # unique per node; also the MQTT client id
BROKER  = '192.0.2.1'           # the Raspberry Pi running Mosquitto (and the sensor AP)
SSID    = 'your-sensor-network'   # 2.4 GHz, WPA2
PSK     = 'change-me'
