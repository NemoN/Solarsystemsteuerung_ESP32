#!/usr/bin/env python3
"""Compile the actual card credential-import code against small host doubles."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
sketch = (root / 'Relaiskarte/Relaiskarte.ino').read_text()
valid = sketch[sketch.index('bool validWifi('):sketch.index('void randomHex(', sketch.index('bool validWifi('))]
load_config = sketch[sketch.index('void randomHex('):sketch.index('void setAllOff()')]
start = sketch.index('bool importPairedWifi(')
importer = sketch[start:sketch.index('void claimPairing()', start)]
code = r'''
#include <Arduino.h>
#include <Preferences.h>
#include <mbedtls/base64.h>
#include <cassert>
#include <cstdio>
#include <map>
#include <string>
#include <vector>
std::map<std::string,std::vector<unsigned char>> mockPreferences;
struct Config { char ssid[33]; char password[64]; char key[33]; char apPassword[17]; };
Config config = {};
Preferences prefs;
bool relayStorageHealthy = true;
int mockPreferenceFailures = 0;
using nvs_handle_t = int;
using esp_err_t = int;
constexpr int ESP_OK = 0, ESP_ERR_NVS_NOT_FOUND = 1, NVS_READONLY = 1;
constexpr char RELAY_NAMESPACE[] = "relay-board";
int openResult = ESP_OK, readResult = ESP_OK;
unsigned randomCalls = 0;
unsigned esp_random() { return ++randomCalls; }
int nvs_open(const char*, int, int* handle) { *handle = 1; return openResult; }
void nvs_close(int) {}
int nvs_get_blob(int, const char* key, void* saved, size_t* length) {
    if (readResult != ESP_OK) return readResult;
    if (!mockPreferences.count(std::string(RELAY_NAMESPACE) + ":" + key)) return ESP_ERR_NVS_NOT_FOUND;
    *length = prefs.getBytes(key, saved, *length);
    return ESP_OK;
}
''' + valid + load_config + importer + r'''
int main() {
 assert(prefs.begin("relay-board", false));
 openResult = ESP_ERR_NVS_NOT_FOUND;
 assert(!loadRelayConfig() && randomCalls == 0 && mockPreferences.empty());
 openResult = ESP_OK;
 mockPreferenceFailures = 1;
 assert(!loadRelayConfig() && !config.key[0] && mockPreferences.empty());
 assert(loadRelayConfig());
 assert(strlen(config.key) == 32 && strlen(config.apPassword) == 16 && !config.ssid[0]);
 const std::string pairingKey(config.key);
 assert(importPairedWifi("PAIR1:SG91c2UtV2lGaQ==:cGFzc3dvcmQxMjM="));
 assert(!std::strcmp(config.ssid,"House-WiFi")&&!std::strcmp(config.password,"password123"));
 assert(pairingKey == config.key);
 const Config saved=config;
 const auto pairedFlash = mockPreferences;
 const auto setupRandomCalls = randomCalls;
 config = {};
 readResult = -1;
 assert(!loadRelayConfig() && mockPreferences == pairedFlash && !config.key[0]);
 readResult = ESP_OK;
 auto& blob = mockPreferences.at("relay-board:config");
 blob.pop_back();
 const auto shortBlob = blob;
 assert(!loadRelayConfig() && blob == shortBlob);
 blob = pairedFlash.at("relay-board:config");
 blob.back() = 'x';
 const auto damagedBlob = blob;
 assert(!loadRelayConfig() && blob == damagedBlob);
 blob = pairedFlash.at("relay-board:config");
 assert(loadRelayConfig() && !std::memcmp(&saved, &config, sizeof(saved)));
 assert(randomCalls == setupRandomCalls);
 assert(!importPairedWifi("PAIR1:SG91c2UtV2lGaQ==:c2hvcnQ="));
 assert(!importPairedWifi("PAIR1::cGFzc3dvcmQxMjM="));
 assert(!importPairedWifi("PAIR1:AA==:cGFzc3dvcmQxMjM="));
 assert(!importPairedWifi("PAIR1:@@@@:cGFzc3dvcmQxMjM="));
 assert(!importPairedWifi("PAIR1:SG91c2UtV2lGaQ=="));
 assert(!importPairedWifi("WRONG:SG91c2UtV2lGaQ==:cGFzc3dvcmQxMjM="));
 assert(!std::memcmp(&saved,&config,sizeof(saved)));
 assert(importPairedWifi("PAIR1:T3Blbg==:"));
 assert(!std::strcmp(config.ssid,"Open")&&!config.password[0]);
 std::puts("PASS: Erweiterung übernimmt gültige WLAN-Daten; ungültige bleiben unverändert.");
}
'''
with tempfile.TemporaryDirectory(prefix='relay-pair-import-') as directory:
    source = Path(directory) / 'test.cpp'
    binary = Path(directory) / 'test'
    source.write_text(code)
    subprocess.run(['c++','-std=c++11','-Wall','-Wextra','-Werror','-fsanitize=address,undefined','-DMOCK_PREF_FAILURE',
                    '-I'+str(root/'tests/relay_ota_mocks'),str(source),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)
