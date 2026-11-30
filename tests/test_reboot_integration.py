from pathlib import Path
import subprocess
import tempfile
root=Path(__file__).resolve().parents[1]
main=(root/'Backload/Backload.ino').read_text()
relay=(root/'Relaiskarte/Relaiskarte.ino').read_text()
proxy=(root/'Backload/WebSerialMonitor.cpp').read_text()
def function(source,signature):
    start=source.index(signature+' {')
    return source[start:source.index('\n}\n',start)+3]
assert 'server.on("/api/reboot", HTTP_POST, rebootController)' in main
assert 'dashboard.server().on("/api/reboot", HTTP_POST, proxyRequest)' in proxy
assert 'server.on("/api/remote-relay/reboot", HTTP_POST, rebootRemoteRelay)' in main
assert 'dashboard.server().on("/api/remote-relay/reboot", HTTP_POST, proxyRequest)' in proxy
assert 'server.on("/api/reboot", HTTP_POST, rebootRelayBoard)' in relay
assert 'if (modeTransition && now - modeRestartAt >= 2500) { savePumpRuntime(true); ESP.restart(); }' in main
assert 'if (rebootPending) { if (now - rebootAt >= 500) ESP.restart(); delay(1); return; }' in relay
relay_loop = function(relay, 'void loop()')
relay_tick = relay_loop[:relay_loop.index('  const uint8_t otaError')]
relay_deadlines = relay_loop[relay_loop.index('  if (factoryResetPending)'):relay_loop.index('  if (bootVerificationPending')]
harness=r'''
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <string>
uint32_t now=42;uint32_t millis(){return now;}
struct Server {std::string h="HeatingUI",body;unsigned n=0;int status=0;
 void (*onRequest)()=nullptr;
 void handleClient(){if(onRequest){onRequest();onRequest=nullptr;}}
 std::string header(const char*){return h;} unsigned args(){return n;}
 void send(int code,const char*,const char* text){status=code;body=text;}
 void sendHeader(const char*,const char*){}
} server;
bool otaActive=false,otaVerificationPending=false,modeTransition=false,busy=false;
unsigned long modeRestartAt=0;
bool remoteRelayAnyBusy(){return busy;}
struct Active {bool value=false;bool active(){return value;} void loop(){}} relayProvisioning,relayOta;
struct RemoteRelayUpdate {
 enum class WatchdogAction {None,CancelRequested,RestartRequired};
 bool value=false;WatchdogAction action=WatchdogAction::None;
 bool active(){return value;} WatchdogAction watchdog(){return action;}
} remoteRelayUpdate;
bool manualControl=true,manualPumpOn=true,physicalPump=true,physicalSolar=true,oilRelease=true;
struct Automatic {bool resetCalled=false;void reset(){resetCalled=true;}} automaticControl;
struct Pump {bool on=true;int direction(){return 1;}void command(bool next,int,uint32_t){on=next;}} pump;
void servicePump(){assert(modeTransition&&!pump.on);physicalPump=physicalSolar=oilRelease=false;}
struct Log {void println(const char*){} template<class... T> void printf(const char*,T...){}} FirmwareLog;
''' + function(main,'void rebootController()') + r'''
using esp_err_t = int;
constexpr int ESP_OK=0,WIFI_AP=2;
bool storageReady=true;
struct {int mode=WIFI_AP; int getMode(){return mode;}} WiFi;
uint32_t otaBootCheckAt=0,lastMeasurement=0;
uint8_t otaBootCheckAttempts=0;
int confirmResult=-1, confirmations=0, rollbacks=0, measurements=0;
esp_err_t esp_ota_mark_app_valid_cancel_rollback(){++confirmations;return confirmResult;}
esp_err_t esp_ota_mark_app_invalid_rollback_and_reboot(){++rollbacks;return -1;}
void measureTemperatures(){assert(!otaVerificationPending);++measurements;}
''' + function(main,'void serviceOtaBootCheck(uint32_t now)') + r'''
bool auth=true,bootVerificationPending=false,factoryResetPending=false,rebootPending=false,pairConnecting=false,reconnect=false;
uint32_t rebootAt=0,factoryResetAt=0;
struct {int restarts=0; void restart(){++restarts;}} ESP;
struct {void store(uint32_t){}} loopHeartbeat;
void updatePairButton(uint32_t){} void delay(unsigned){}
bool authorized(){return auth;}
''' + function(relay,'void rebootRelayBoard()') + relay_tick + relay_deadlines + '}\n' + r'''
int main(){
 server.h="evil";rebootController();assert(server.status==403&&!modeTransition&&physicalPump);
 server.h="HeatingUI";server.n=1;rebootController();assert(server.status==400&&!modeTransition);
 server.n=0;otaActive=true;rebootController();assert(server.status==409&&!modeTransition);otaActive=false;
 otaVerificationPending=true;rebootController();assert(server.status==409&&!modeTransition);otaVerificationPending=false;
 busy=true;rebootController();assert(server.status==409&&!modeTransition);busy=false;
 remoteRelayUpdate.value=true;rebootController();assert(server.status==409&&!modeTransition&&server.body.find("Update der Relaiskarte")!=std::string::npos);remoteRelayUpdate.value=false;
 relayProvisioning.value=true;rebootController();assert(server.status==409&&!modeTransition);relayProvisioning.value=false;
 // Nach festgestelltem Hänger bleibt ein ausdrücklicher manueller Neustart möglich.
 remoteRelayUpdate.value=true;remoteRelayUpdate.action=RemoteRelayUpdate::WatchdogAction::RestartRequired;
 rebootController();assert(server.status==202&&modeTransition&&!manualControl&&!manualPumpOn&&automaticControl.resetCalled);
 assert(!physicalPump&&!physicalSolar&&!oilRelease&&modeRestartAt==42);
 rebootController();assert(server.status==409);
 auth=false;rebootRelayBoard();assert(server.status==403&&!rebootPending);
 auth=true;server.n=1;rebootRelayBoard();assert(server.status==400&&!rebootPending);server.n=0;
 relayOta.value=true;rebootRelayBoard();assert(server.status==409&&!rebootPending);relayOta.value=false;
 bootVerificationPending=true;rebootRelayBoard();assert(server.status==409&&!rebootPending);bootVerificationPending=false;
 factoryResetPending=true;rebootRelayBoard();assert(server.status==409&&!rebootPending);factoryResetPending=false;
 pairConnecting=true;rebootRelayBoard();assert(server.status==409&&!rebootPending);pairConnecting=false;
 reconnect=true;rebootRelayBoard();assert(server.status==409&&!rebootPending);reconnect=false;
 rebootRelayBoard();assert(server.status==200&&server.body=="REBOOT1:OK"&&rebootPending&&rebootAt==42);
 rebootRelayBoard();assert(server.status==409);

 rebootPending=false;
 now=UINT32_MAX-300;
 server.onRequest=[](){++now;rebootRelayBoard();};
 loop();assert(rebootPending && ESP.restarts==0);
 now+=499;loop();assert(ESP.restarts==0);
 ++now;loop();assert(ESP.restarts==1);
 rebootPending=false;
 server.onRequest=[](){factoryResetPending=true;factoryResetAt=++now;};
 loop();assert(ESP.restarts==1);
 now+=500;loop();assert(ESP.restarts==2);

 otaVerificationPending=true;
 otaBootCheckAt=UINT32_MAX-4000;
 now=otaBootCheckAt+9999;serviceOtaBootCheck(now);assert(confirmations==0);
 ++now;serviceOtaBootCheck(now);assert(confirmations==1 && otaVerificationPending);
 now+=999;serviceOtaBootCheck(now);assert(confirmations==1);
 ++now;serviceOtaBootCheck(now);assert(confirmations==2 && rollbacks==0);
 now+=1000;serviceOtaBootCheck(now);assert(confirmations==3 && rollbacks==1);
 now+=10000;serviceOtaBootCheck(now);assert(confirmations==3 && rollbacks==1 && otaVerificationPending && !measurements);
 otaBootCheckAttempts=0;otaBootCheckAt=now;
 now+=10000;serviceOtaBootCheck(now);
 confirmResult=ESP_OK;now+=1000;serviceOtaBootCheck(now);
 assert(confirmations==5 && rollbacks==1 && !otaVerificationPending && measurements==1 && lastMeasurement==now);
 otaVerificationPending=true;otaBootCheckAttempts=0;storageReady=false;
 now+=10000;serviceOtaBootCheck(now);assert(confirmations==5 && rollbacks==2 && otaVerificationPending);
 puts("PASS: Authentifizierter Neustart, Schutzsperren und sicheres Abschalten.");
}
'''
with tempfile.TemporaryDirectory(prefix='backload-reboot-') as temp:
    cpp=Path(temp)/'test.cpp';binary=Path(temp)/'test';cpp.write_text(harness)
    subprocess.run(['c++','-std=c++11','-Wall','-Wextra','-Werror',str(cpp),'-o',str(binary)],check=True)
    subprocess.run([str(binary)],check=True)
