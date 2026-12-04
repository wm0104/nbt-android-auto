// libNbtAndroidAuto.so - the "CarPlay / Android Auto" entry under ConnectedDrive (HMI plugin, in the installed package;
// under Multimedia until 2026-12-04, see the parking assistant below).
//
// The picture is not drawn by this page: nbt_decoder shows the car's video window in front of the HMI. This plugin
//   - the main page is the hold state 13 (user 2026-12-04: the entry and start at boot open it directly; the menu page
//     10 and the status page 14 are gone, see "the pages" below), iDrive's TerminalUI page type, always in full screen
//     (user 2026-12-04: one look for every status), the picture flag cleared (/fs/ram3/nbt-aa-hidden removed): the
//     picture while a session runs, else the connection status (from /fs/ram3/nbt-aa-state, written by native_service
//     at least every 2 s) and "Press OPTION for ... Settings" under it. Its focus creates /fs/ram3/nbt-aa-request
//     (native_service waits for it while "Connect automatically" is off: gate-on in the package).
//   - OPTION there: iDrive's option panel with Settings (40), Advanced (42) and "Reset values" (44) behind it
//   - brings Android Auto / CarPlay to the front: iDrive is moved to the inert hold state 13, where controller turns /
//     pushes / tilts do nothing in iDrive (nbt_knob forwards them to the phone). Same idea as the NBT-AAD reference
//     rhmiapp state 13 and iDrive's own ST_CarPlay state.
//   - 13 in full screen (2026-11-28): iDrive gives it the controller, so tilts and BACK stay on it (no more re-holds
//     after BACK / tilts, no more nbt_knob guards)
//   - MENU / MEDIA / NAV / COM / MAP / OPTION leave the page the iDrive way: the picture hides, the session keeps running
//     in the background; the entry brings it back at once.
//   - "Reboot" (Advanced; page 33 asks, Yes leads to the inert page 34, No back to 42): reboots the head unit with nbt_reset
//     (UDS 11 01 through the gateway).
// Hold states 13..20 are nested (see "hold states" below). Loop guard: at most 10 hold events per minute.
// ABI as in experiments/png-pipeline/dynamic_image_plugin.cpp (vehicle-tested PluginApp ctor, addHandler(state,1,...) focus events, post()).
// Checked in this car's libraries: PluginApp::triggerEvent(unsigned), updateModel(unsigned, TextID const&),
// TextID(unsigned) = ID(id, 0x28) (libCoreFramework.A.so); focusEvent/parentId are known to this HmiMain3D.
#include "nbt_image_abi.hpp"
#include <fcntl.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>
#include <spawn.h>
#include <signal.h>
#include <pthread.h>
#include <new>
extern char** environ;
namespace bmw {
class IDispatcher; class Bundle; class IPluginApp;
// Parcel (libCoreFramework): 0x14 bytes {data, size, capacity, allocator, position} (Parcel() @0xbd46). Parcel(bool)
// is only used for setProperty below; those parcels are created once and kept (no exported destructor).
class Parcel { public: Parcel(bool); bool readBool(bool&) const; private: uint32_t storage_[5]; };
template<class R,class A1,class A2,class A3,class A4> struct Delegate {
    void* object;
    R (*stub)(void*,A1);
};
typedef Delegate<bool,const Parcel&,void,void,void> ActionDelegate;
typedef Delegate<bool,const BasicString<unsigned short>&,void,void,void> CdsDelegate;
class TextID {
public:
    explicit TextID(unsigned id);   // _ZN3bmw6TextIDC1Ej -> ID(id, 0x28): {u32 id, u32 type}, trivially destructible
private:
    uint32_t storage_[4];           // 8 bytes used, extra room is harmless
};
class PluginApp {
public:
    PluginApp(IDispatcher&,BasicString<char>,const Bundle&,const Bundle&);
    ~PluginApp();
    void post(Runnable*,unsigned);
    void triggerEvent(unsigned);
    void updateModel(unsigned,const TextID&);
    void updateModel(unsigned,int);   // _ZN3bmw9PluginApp11updateModelEji (in this car's libAppFramework.A.so)
    void addHandler(unsigned,unsigned,const ActionDelegate&);
    // _ZN3bmw9PluginApp10addHandlerEjRKNS_8DelegateIbRKNS_6ParcelEvvvEE: an raAction's handler (the command map that
    // PluginApp::invokeCommand(action id, parcel) calls, libAppFramework.A.so 2026-11-27)
    void addHandler(unsigned,const ActionDelegate&);
    void updateModel(unsigned,bool);  // raBoolModel (checkbox)
    // this car's libAppFramework.A.so (2026-11-17): start() = state 0/4 -> 1 + PluginAppHandler::start() (the queue of
    // post()ed runnables is served from then on); the HMI calls it only when the page is first opened.
    bool start();
    void cdsAddPropertyChangedEventHandler(BasicString<char>&,unsigned,const CdsDelegate&);
    // _ZN3bmw9PluginApp11setPropertyEjjRKNS_6ParcelE: component, RHMI property id (1 enabled, 2 selectable, 3 visible,
    // as in BimmerGestalt's RHMIProperty), value
    void setProperty(unsigned,unsigned,const Parcel&);
private:
    uint32_t opaque_[1024];
};
}
namespace {
const char* const kRequest="/fs/ram3/nbt-aa-request";
const char* const kHidden="/fs/ram3/nbt-aa-hidden";
const char* const kState="/fs/ram3/nbt-aa-state";
const char* const kLeave="/fs/ram3/nbt-aa-leave";
// BACK (car 2026-11-17): iDrive's BACK goes back in iDrive's history, also from the deepest hold level (log: "hold focus
// 0, level 7" -> "page left", never level 6), so it left Android Auto while the phone went back as well. nbt_knob writes
// this flag on the driver's BACK while the picture is on screen; when the page is left within 2 s of it, the Checker
// brings Android Auto back with one hold event (hold(): 1 per s, 10 per minute).
// TerminalUI (2026-11-28): the hold state 13 is a <terminalUI> state (iDrive's CTerminalUIState, the stock
// TerminalUIApp's page type). Its property 13 is TERMINALUI_FULLSCREEN (HmiMain3D CTerminalUIState::setProperty,
// 0x896338e in this build: property id - 11 indexes its jump table; 13 with a bool true -> changeToFullscreeenView,
// false -> changeToNormalView). Set on every focus of state 13. Its raAction (726) is what the state sends for the
// controller events it takes (onViewEvent / mapKeyCodeToA4AParam): only counted and logged for now.
const unsigned kTuiFullscreenProperty=13, kTuiAction=726;
// Start at boot (car 2026-11-28): with the TerminalUI hold state in the app, iDrive ignores every focus event of ours
// until one of our pages has been opened (boot: 8..10 events to 13 and to the status page 14, none taken; with the hold
// state a plain hmiState again, taken at once). An actionEvent on a combinedAction is performed (HmiMain3D
// CActionEvent::perform: only a plain hmiAction is refused), so until a page of ours has had the focus, hold() sends
// actionEvent 785: combinedAction 727 = raAction 728 (logged) + hmiAction 729 to the hold state 13, as if the driver had
// chosen the entry (to page 10 until 2026-12-04, which then held from there).
const unsigned kEvOpenApp=785, kOpenAppAction=728;
// In full screen the state also keeps MENU and BACK from iDrive (car 2026-11-28; OPTION, COM, MEDIA, NAV, MAP still
// reach it). On MENU and a long BACK (a short one goes to the phone), nbt_knob writes kTuiKey; KeyWatch (every 100 ms
// while the hold state has the focus) then sets the property back to false (changeToNormalView: iDrive gets its keys
// again) and answers with kRekey, on which nbt_knob sends that key to iDrive once more.
const char* const kTuiKey="/fs/ram3/nbt-aa-tuikey";
const char* const kRekey="/fs/ram3/nbt-aa-rekey";
const unsigned kHoldState=13, kEvHold=52, kFocus=1, kVisible=11;
// The status line of the hold state 13, model 761 (user 2026-12-04: iDrive covers the start of the line in full
// screen): the status texts with leading spaces, ids kHoldPadFirst.. in the order of kHoldPadOf
// (make_aa_entry_resources.py, HOLD_STATUS). Under it, on two lines, where the settings are (user 2026-12-04): model
// 762 "Press OPTION for" (XML), model 763 "CarPlay Settings." / Android Auto / both, by the phone (TargetPoll); the same
// leading spaces.
const unsigned kHoldStatusModel=761, kHoldPadFirst=70, kHintModel=763;
const unsigned kHoldPadOf[]={2,3,4,5,6,7,8,9,46};
unsigned holdText(unsigned text) {
    for(unsigned i=0;i<sizeof(kHoldPadOf)/sizeof(kHoldPadOf[0]);++i)if(kHoldPadOf[i]==text)return kHoldPadFirst+i;
    return text;
}
// --- the pages (user 2026-12-04; the menu page 10 of 2026-11-27 and the status page 14 are gone): ConnectedDrive ->
//   "CarPlay / Android Auto" opens the hold state 13 (above). OPTION there: iDrive's option panel -> Settings, page 40:
//     [x] Connect automatically (827 / model 790): no gate-on in the package; unticked = the phone waits until our page
//       is opened (kRequest)
//     [x] Listen to audio (828 / 791): ticked while the main source is Android Auto's / CarPlay's (nbt_knob's
//       nbt-aa-source vs nbt-aa-auxsource); a click asks nbt_knob (nbt-aa-listen) for that source and play; greyed out
//       without a session
//     [x] Hold BACK to show (no hold-back-off),
//     [ ] Show info overlay (panel-at-start; also on / off at once, user 2026-11-28),
//     Advanced -> page 42: [x] Full screen display * (no split800), [ ] Use software decoder * (decoder.sw), [ ] Limit frame rate * (decoder.30fps: the phone
//       is asked for 30 fps), [ ] Show frame rate (decoder.showfps, nbt_decoder's overlay), [x] Display volume changes
//       (no decoder.novolume), [ ] Use large info overlay (decoder.panelsize "full"), [ ] Alternative overlay position
//       (decoder.altoverlay: nbt_decoder's trip box next to the phone's navigation bar, lower; 2026-12-03),
//       [ ] Prefer rounded corners (carplay.rounded: CarPlay's rounded corners, unticked square ones, from the next
//       connection; CarPlay only), [ ] Maintain Bluetooth * (maintain-bt-on; unticked by default since 2026-12-03, user:
//       the CarPlay-only call mode and no natp shim, from the next boot; boot.sh), [ ] TEL to CarPlay when BT off
//       (tel-to-carplay: in that mode the controller's TEL key opens CarPlay's Phone app; nbt_knob at each press),
//       [ ] Favourites before Recent calls (favourites-first: in that mode the steering wheel's PHONE key shows the
//       iPhone's favourites first in the cluster, nbt_knob at each press; until 2026-12-03 "CALL to CarPlay when BT
//       off", call-to-carplay), [ ] NAV to CarPlay / Android Auto (nav-to-phone: the controller's NAV brings the
//       picture to the front and opens the phone's navigation, nbt_knob at each press; the text follows the phone
//       connected, model 760), [ ] BMW to favourite 8 (bmw-to-fav8: the car's icon in CarPlay / Android Auto presses
//       favourite 8 instead of MENU, nbt_knob at each press), [ ] Debug interaction (decoder.debuginteraction: nbt_decoder keeps the picture hidden,
//       so iDrive's behaviour on our pages can be watched; 2026-11-28), Reboot (pages 33 / 34)
//     Reset values -> page 44: Yes / No; Yes removes every flag below, then both go back to page 40 (BACK)
// Checkboxes are raActions (PluginApp::addHandler(action, delegate)): the plugin flips the flag file and sets the
// raBoolModel. Flags are read live by their users (native_service before every connection, nbt_knob on every BACK,
// nbt_decoder every second); those marked * (in the text) only apply after a reboot.
const char* const kPkgDir="/var/opt/hmi/data/rw/NbtAndroidAutoRT/";
const unsigned kSettingsState=40, kAdvancedState=42, kResetState=44;
const unsigned kListenButton=828, kPropEnabled=1;
// OPTION in Android Auto / CarPlay (user 2026-11-28): the hold state's optionComponents (XML), iDrive's own option
// panel, titled by model 759, with only Settings (829 -> page 40). Car 2026-11-28: a focus event to page 40 on OPTION
// was ignored, iDrive's OPTION took the focus.
enum Flag { kFlagGate, kFlagSplit, kFlagBackOff, kFlagPanelAuto, kFlagLarge, kFlagSw, kFlag30, kFlagFps, kFlagNoVolume,
            kFlagDebug, kFlagRestoreSource, kFlagAltOverlay, kFlagRounded, kFlagBtOn, kFlagTelCp, kFlagFavFirst,
            kFlagNavPhone, kFlagBmwFav8, kFlags };
const char* const kFlagFile[kFlags]={"gate-on","split800","hold-back-off","panel-at-start","decoder.panelsize","decoder.sw",
                                     "decoder.30fps","decoder.showfps","decoder.novolume","decoder.debuginteraction",
                                     "restore-source-off","decoder.altoverlay","carplay.rounded","maintain-bt-on",
                                     "tel-to-carplay","favourites-first","nav-to-phone","bmw-to-fav8"};
// the files "Reset values" removes besides kFlagFile (older settings; maintain-bt-off: Maintain Bluetooth until
// 2026-12-03, when it was on by default; call-to-carplay: "CALL to CarPlay when BT off" until 2026-12-03;
// decoder.panelpage2: the overlay's "Vehicle" page kept by the cluster's overlay menu, nbt_knob)
const char* const kOldFlags[]={"anamorph","center800","classic","decoder.hw","start-at-boot.off","nav-off","maintain-bt-off",
                               "call-to-carplay","decoder.panelpage2"};
void pkgPath(const char* name,char* out,size_t size) { snprintf(out,size,"%s%s",kPkgDir,name); }
bool flagSet(Flag f) {
    char path[128];pkgPath(kFlagFile[f],path,sizeof(path));
    if(f!=kFlagLarge)return access(path,F_OK)==0;
    char b[16]={0};const int fd=open(path,O_RDONLY);   // decoder.panelsize: "full" = large
    if(fd<0)return false;
    const int n=read(fd,b,sizeof(b)-1);close(fd);
    return n>=4&&!strncmp(b,"full",4);
}
void flagWrite(Flag f,bool on) {
    char path[128];pkgPath(kFlagFile[f],path,sizeof(path));
    if(!on){unlink(path);return;}
    const int fd=open(path,O_WRONLY|O_CREAT|O_TRUNC,0644);
    if(fd<0)return;
    if(f==kFlagLarge)write(fd,"full\n",5);
    close(fd);
    if(f==kFlagSplit){char a[128];pkgPath("anamorph",a,sizeof(a));unlink(a);}
}
// a checkbox: its action, raBoolModel, flag, and whether ticked means the flag is there (else: absent)
struct Box { unsigned action,model; Flag flag; bool tickedWhenSet; };
const Box kBoxes[]={{702,790,kFlagGate,false},{711,792,kFlagSplit,false},{712,793,kFlagBackOff,false},
                    {713,794,kFlagPanelAuto,true},{714,795,kFlagLarge,true},{721,796,kFlagSw,true},
                    {722,797,kFlag30,true},{723,798,kFlagFps,true},{724,799,kFlagNoVolume,false},
                    {725,789,kFlagDebug,true},{733,786,kFlagRestoreSource,false},{735,787,kFlagAltOverlay,true},
                    {736,788,kFlagRounded,true},{737,780,kFlagBtOn,true},{738,781,kFlagTelCp,true},
                    {739,782,kFlagFavFirst,true},{740,783,kFlagNavPhone,true},{741,784,kFlagBmwFav8,true}};
const int kBoxCount=sizeof(kBoxes)/sizeof(kBoxes[0]);
const unsigned kListenAction=703, kListenModel=791, kResetYes=731, kResetNo=732, kRebootNo=734;
const unsigned kEvHoldAlt=54;                        // focus event to hold state 13 (fallback when 52 is ignored)
// The real reason iDrive "ignored" 52 / 54 (car 2026-11-18, HmiMain3D CFocusEvent::perform @0x88fd70b): every focus
// event object counts its performs and refuses from the 12th on ("FocusEvent counter > 10"; never reset, only apps with
// the RHMI permission rhmi.unlimitedfocusevents are exempt). So the XML has a pool of 500 focus events (200..699, all
// to hold state 13); hold() uses each 10 times, then the next, and moves on at once after an ignored one.
const unsigned kEvPoolFirst=200, kEvPoolCount=500, kEvPoolUses=10;   // 500 (user 2026-11-18: long drives), was 100
// text ids in NbtAndroidAuto_ALL_Texts.zip (make_aa_entry_resources.py)
enum { kTxtConnectUsb=2, kTxtNoPhone=3, kTxtStarting=4, kTxtRunning=5, kTxtReplug=6, kTxtUnsupported=7,
       kTxtServiceDown=8, kTxtSeveral=9, kTxt169=11, kTxtWide=12, kTxt169On=16, kTxtWideOn=17,
       kTxtReboot=46,
       kTxtTitleAny=1, kTxtTitleCarPlay=57, kTxtTitleAndroid=58,
       kTxtListenAny=59, kTxtListenCarPlay=60, kTxtListenAndroid=61,
       kTxtSettings=50, kTxtSettingsCarPlay=62, kTxtSettingsAndroid=63,
       kTxtNavAny=64, kTxtNavCarPlay=65, kTxtNavAndroid=66, kTxtHintCarPlay=68, kTxtHintAndroid=69, kTxtHintAny=79 };
// By the phone that is connected (user 2026-11-28): the page titles (model 759, TargetPoll) and the "Listen to ..."
// checkbox (model 757, showModels). Not the entry button (model 3, stays "CarPlay / Android Auto"): with the entry
// button's model changed at run time, iDrive ignored every focus event of ours after a boot until the app had been
// entered by hand (car 2026-11-28: start at boot, long BACK).
const unsigned kTitleModel=759, kListenTextModel=757;
const unsigned kNavTextModel=760;   // "NAV to CarPlay" / "NAV to Android Auto" / both (Advanced, user 2026-12-03)
const unsigned kOptionSettingsModel=758;   // the OPTION panel's button: "CarPlay Settings" / "Android Auto Settings"
void touch(const char* path) { int fd=open(path,O_WRONLY|O_CREAT|O_TRUNC,0644); if(fd>=0)close(fd); }
// --- automatic start of the Android Auto service (boot.sh of the persistent package), like the NBT-AAD reference:
// QNX spawn() into a new process group, no zombie, stdin/out/err /dev/null. Rate-limited to one start per 30 s.
const char* const kBoot="/var/opt/hmi/data/rw/NbtAndroidAutoRT/boot.sh";
long g_lastLaunch=0;
long mono_s() { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (long)t.tv_sec; }
void launchService() {
    long t=mono_s();
    if(g_lastLaunch&&t-g_lastLaunch<30)return;
    g_lastLaunch=t;
    if(access(kBoot,R_OK)!=0)return;
    int nul=open("/dev/null",O_RDWR);
    if(nul<0)return;
    int fdmap[3]={nul,nul,nul};
    struct inheritance inh;
    memset(&inh,0,sizeof(inh));
    inh.flags=SPAWN_SETGROUP|SPAWN_SETSIGDEF|SPAWN_SETSIGMASK|SPAWN_NOZOMBIE;
    inh.pgroup=SPAWN_NEWPGROUP;
    sigfillset(&inh.sigdefault);
    sigemptyset(&inh.sigmask);
    char* argv[]={(char*)"/bin/sh",(char*)kBoot,0};
    char* envp[]={(char*)"PATH=/bin:/usr/bin:/sbin:/usr/sbin:/opt/sys/bin",0};
    spawn("/bin/sh",3,fdmap,&inh,argv,envp);
    close(nul);
}
void plog(const char* what,int a);
// started once from create(): factory-time posts did not run on this HMI (2026-11-06), so a detached thread waits
// no delay (user 2026-11-12): boot.sh is started as soon as the HMI has created the plugin
void* autostartThread(void*) { launchService(); return 0; }
long now_s() { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (long)t.tv_sec; }
long long now_ms() { struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t); return (long long)t.tv_sec*1000+t.tv_nsec/1000000; }
// small diagnostic log (car 2026-11-07: after a while MENU no longer left Android Auto); bounded to 64 KB
void plog(const char* what,int a=0) {
    const char* const path="/fs/ram3/nbt-aa-plugin.log";
    struct stat st;
    int flags=O_WRONLY|O_CREAT|O_APPEND;
    if(stat(path,&st)==0&&st.st_size>65536)flags=O_WRONLY|O_CREAT|O_TRUNC;
    int fd=open(path,flags,0644);
    if(fd<0)return;
    struct timespec t; clock_gettime(CLOCK_MONOTONIC,&t);
    char line[96]; int n=snprintf(line,sizeof(line),"%ld.%03ld %s %d\n",(long)t.tv_sec,t.tv_nsec/1000000,what,a);
    if(n>0)write(fd,line,(size_t)n);
    close(fd);
}
// the status text for native_service's state file
static unsigned statusText(const char* buf, bool* running) {
    const bool phone=strstr(buf,"phone=1")!=0;
    if(strstr(buf,"state=running")){*running=true;return kTxtRunning;}
    if(strstr(buf,"state=connecting")||strstr(buf,"state=starting_decoder")||strstr(buf,"state=draining")) return kTxtStarting;
    if(strstr(buf,"state=replug_required")) return kTxtReplug;
    if(strstr(buf,"state=unsupported_device")) return kTxtUnsupported;
    if(strstr(buf,"state=several_devices")) return kTxtSeveral;
    if(strstr(buf,"state=waiting_for_hmi")) return phone?kTxtStarting:kTxtNoPhone;   // request just written
    if(strstr(buf,"state=waiting_for_phone")) return kTxtNoPhone;
    return kTxtConnectUsb;
}
// reads native_service's public status; returns the text to show, *running = Android Auto session active
int g_phoneKind=0;   // native_service's kind=: 0 unknown, 1 Android, 2 CarPlay
unsigned readStatus(bool* running) {
    *running=false;
    struct stat st;
    if(stat(kState,&st)!=0||time(0)-st.st_mtime>8) return kTxtServiceDown;   // rewritten every 2 s while alive
    char buf[160]; int fd=open(kState,O_RDONLY); if(fd<0) return kTxtServiceDown;
    ssize_t n=read(fd,buf,sizeof(buf)-1); close(fd); if(n<=0) return kTxtServiceDown; buf[n]=0;
    const unsigned text=statusText(buf,running);
    g_phoneKind=strstr(buf,"kind=carplay")?2:strstr(buf,"kind=android")?1:0;
    // 2026-11-24: a setting change started nbt_decoder again, its picture comes back only after a reboot ("Restart
    // system" below on the same page)
    return strstr(buf,"reboot=1")?kTxtReboot:text;
}
class Entry;
// --- hold states (car 2026-11-07, second design) ---------------------------------------------------------------------
// Problem: every tilt LEFT acted as BACK and every tilt RIGHT opened the split screen; each was undone with a focus event
// (triggerEvent 52). After a few dozen of them the HMI stopped honouring the event (picture gone until a reboot).
// Now: kHoldCount nested inert states (13 .. 13+N-1, each the parent of the next, focus event 52 targets the deepest).
// 2026-11-17: one hold state only. 2026-11-28: a TerminalUI page in full screen keeps the controller and BACK from
// iDrive itself; the re-holds after BACK, tilt left / right and side panels are gone. Hold events now only for show
// requests (a long BACK, start at boot, calls, NAV).
const unsigned kHoldCount=1;
// Decides, shortly after a hold state lost focus, what happened:
//   another hold state has the focus (BACK climbed a level)         -> nothing
//   a hard key was pressed (flag from nbt_knob)                      -> hide
//   a hold state is still visible (side panel / popup)              -> one re-hold (rate-limited), else wait
//   else (MENU, MEDIA, ... left the page)                           -> hide
class Checker : public bmw::Runnable {
public:
    Entry* e; bool pending;
    Checker():e(0),pending(false) {}
    void run();
};
// Safety net: 2.5 s after a re-hold attempt a hold state must have the focus; otherwise the picture is hidden, so turns
// and presses never drive an invisible iDrive page underneath.
class Verifier : public bmw::Runnable {
public:
    Entry* e; bool pending;
    Verifier():e(0),pending(false) {}
    void run();
};
struct HoldSlot { Entry* e; unsigned idx; };
class KeyWatch : public bmw::Runnable {
public:
    Entry* e; bool pending;
    KeyWatch():e(0),pending(false) {}
    void start();
    void run();
};
// Back to the page before after a question page: to 40 after "Reset" (Yes or No), to 42 after "Reboot" (No). The
// BACK key, as the driver would press it (nbt_knob sends it: /fs/ram3/nbt-aa-hmi-key 02). Focus events to the page
// before were not taken from the question page (car 2026-12-01: ten in a row, none took). 1.2 s later it is logged
// whether that page has the focus (menuMask).
class BackTo : public bmw::Runnable {
public:
    bmw::PluginApp* app; Entry* e; unsigned bit; const char* name; bool checking;
    BackTo(unsigned b,const char* n):app(0),e(0),bit(b),name(n),checking(false) {}
    void go(unsigned delay) { if(app){checking=false;app->post(this,delay);} }
    void run();
};
// Show request (2026-11-17, to replace favourite 8): a program creates /fs/ram3/nbt-aa-show; the poll below removes it
// and, while Android Auto runs, sends the hold focus event (52/54, through hold(): rate limit and loop guard apply) to
// bring the picture to the front from wherever iDrive is. Open: whether iDrive honours the focus event while another
// application is in front: car 2026-11-17, yes - brought to the front at once. The poll starts 5 s after the plugin is
// created (so it also serves "Start at boot", before the page was ever opened) and again from the focus handlers.
const char* const kShowRequest="/fs/ram3/nbt-aa-show";
// Early start (2026-11-17): car log of 2026-11-17 - nothing post()ed ran before the page was first opened (the HMI calls
// PluginApp::start() only then), so the show request did nothing at boot. create() now calls start() itself (a later
// start() from the HMI finds state 1 and just returns true; init()/onInit still come from the HMI as before).
// Car data: CDS properties driving.gear and sensors.PDCStatus (names from NBT-AAD's EVO app), subscribed 3 s after
// create; every change goes to the plugin log and to /fs/ram3/nbt-aa-gear / nbt-aa-pdc. Car 2026-11-17: both exist on
// this NBT; '{"PDCStatus":1}' = parking assistant on screen, 2 = off; gear read '{"gear":15}' in P.
// Back after parking (user 2026-11-17: after the parking assistant iDrive returned to its last screen, not to Android
// Auto): when PDCStatus becomes 1 while the picture is on screen (no nbt-aa-hidden yet: the PDC value comes ~150 ms
// before the page loses focus), its end (2) creates the show request, so Android Auto comes back.
void cdsText(const bmw::BasicString<unsigned short>& v,char* out,size_t size) {
    const unsigned short* p=*reinterpret_cast<const unsigned short* const*>(&v);   // data_ = the UTF-16 text itself
    size_t n=0;
    while(p&&p[n]&&n<size-1){out[n]=p[n]<0x80?(char)p[n]:'?';++n;}
    out[n]=0;
}
void cdsLog(const char* name,const char* file,const bmw::BasicString<unsigned short>& v) {
    char text[160];cdsText(v,text,sizeof(text));
    char line[200];snprintf(line,sizeof(line),"CDS %s = '%s'",name,text);
    plog(line,0);
    int fd=open(file,O_WRONLY|O_CREAT|O_TRUNC,0644);
    if(fd>=0){size_t l=strlen(text);text[l]='\n';write(fd,text,l+1);close(fd);}
}
bool onGear(void*,const bmw::BasicString<unsigned short>& v){cdsLog("driving.gear","/fs/ram3/nbt-aa-gear",v);return true;}
// Night mode (user 2026-11-17: Waze stayed white at night): the core advertises the NIGHT_MODE sensor but nothing fed it,
// so the phone always got day. NBT-AAD's vehicle.dayNightChangeOver answers '{"error":400}' on this NBT: HmiMain3D's CDS
// table has no day/night property (car 2026-11-17). controls.headlights ('{"headlights":%d}') is used instead and goes
// to /fs/ram3/nbt-aa-headlights, read by the session: headlights on = night.
bool onHeadlights(void*,const bmw::BasicString<unsigned short>& v){cdsLog("controls.headlights","/fs/ram3/nbt-aa-headlights",v);return true;}
// Parking assistant over Android Auto (car 2026-11-19, decoder mode):
// - on: the Checker sometimes saw the hold page still visible under it and took the focus back, so the picture covered
//   the parking assistant. Now the picture is hidden at once and nothing is held while it is on.
// - "was Android Auto on screen": iDrive took the focus from our page ~0.9 s BEFORE PDCStatus became 1, so the hidden flag
//   alone said no. Our page losing the focus with the picture shown less than 3 s before counts too.
// - off with its button: iDrive returns to the application it saved when the parking screen opened (HmiMain3D,
//   docs/PARKING-RETURN.md). As applicationType "Multimedia" that was application 1, whose return is the screen of the
//   current audio source; ours (f6) has none, so iDrive stayed on its inactive parking screen, took no focus event of
//   ours, and only a controller key got it off (until 2026-12-04: MENU from nbt_knob, then the hold; until 2026-11-28
//   NAV). Since 2026-12-04 the plugin is applicationType "OnlineServices" (application 7, the ConnectedDrive menu, car
//   2026-12-04: the parking screen saves 7 and iDrive comes back into our app by itself). It opened our page 10 then
//   (the entry's page) and the plugin held from there; since 2026-12-04 (later) the entry's page is the hold state 13
//   itself, so iDrive's return is the picture (holdFocus). Already back on the hold page (its focus before the parking
//   assistant's off): the picture again.
bool g_pdcFromAa=false;       // the parking assistant came up over the Android Auto picture
volatile bool g_pdcBack=false; // the parking assistant went off over Android Auto (TargetPoll: see above)
long long g_pdcReturnUntil=0;  // after the parking assistant's off: iDrive's return expected until then (logged)
bool g_pdcActive=false;       // parking assistant on: never hold, picture hidden
// The display coming on (user 2026-12-03): with the car unlocked, the NBT starts with its display off; CarPlay /
// Android Auto connects and is shown, and when the driver presses START, the display comes on, the picture shows for a
// second, then iDrive puts its own pages in front. CDS driving.keyPosition (the key / terminal state) and hmi.display
// (the display's state) are watched: their values are not known yet, so every value goes to the plugin log
// ("CDS driving.keyPosition = ...") and ANY change of either opens a 12 s window (g_powerChangeMs). In it, if our page
// lost the focus while the picture was the last thing the driver had (shown or focused after their last iDrive key),
// the show request brings it back, at most 3 times, 2 s apart (TargetPoll::run). Not car-tested.
long long g_powerChangeMs=0,g_lastWantMs=0,g_powerShowMs=0;
int g_powerShows=0;
void powerValue(const char* name,const char* file,const bmw::BasicString<unsigned short>& v,char* last,size_t size) {
    char text[160];cdsText(v,text,sizeof(text));
    const bool first=!last[0];
    const bool changed=!first&&strcmp(text,last)!=0;
    snprintf(last,size,"%s",text[0]?text:"(empty)");
    cdsLog(name,file,v);
    if(changed){g_powerChangeMs=now_ms();g_powerShows=0;plog("display / key state changed: the picture is kept in front for 12 s",0);}
}
bool onKeyPosition(void*,const bmw::BasicString<unsigned short>& v){
    static char last[160]="";powerValue("driving.keyPosition","/fs/ram3/nbt-aa-keyposition",v,last,sizeof(last));return true;}
bool onHmiDisplay(void*,const bmw::BasicString<unsigned short>& v){
    static char last[160]="";powerValue("hmi.display","/fs/ram3/nbt-aa-hmidisplay",v,last,sizeof(last));return true;}
long long g_pdcOffMs=-100000; // when it last went off over Android Auto
long long g_aaLeftMs=-100000; // our page last lost the focus with the picture shown
bool onPdc(void*,const bmw::BasicString<unsigned short>& v){
    cdsLog("sensors.PDCStatus","/fs/ram3/nbt-aa-pdc",v);
    char text[160];cdsText(v,text,sizeof(text));
    const char* d=text;while(*d&&(*d<'0'||*d>'9'))++d;
    const int st=*d?atoi(d):-1;
    if(st==1){
        if(!g_pdcActive){
            g_pdcFromAa=access(kHidden,F_OK)!=0||now_ms()-g_aaLeftMs<3000||now_ms()-g_pdcOffMs<3000;
            plog("parking assistant on, Android Auto was on screen",g_pdcFromAa?1:0);
        }
        g_pdcActive=true;
        touch(kHidden);
    }
    else if(st==2){
        g_pdcActive=false;
        if(g_pdcFromAa){
            g_pdcFromAa=false;
            g_pdcOffMs=now_ms();
            unlink(kLeave);
            g_pdcBack=true;                                   // TargetPoll: iDrive's own return, then CarPlay
            plog("parking assistant off: back to Android Auto",0);
        }
    }
    return true;
}
// iDrive's call screens (user 2026-11-20: during calls iDrive takes the screen from Android Auto; NAV brought it back).
// A call that starts (connection 090 in the 100E table; nbt_knob: /fs/ram3/nbt-aa-call while it is up) with Android
// Auto on screen, or left less than 3 s before (the call screen can come first), is "over Android Auto" until 6 s after
// it ends. Meanwhile our page losing the focus for 2.5 s without an iDrive key is one of iDrive's call screens (car
// 2026-11-20: one when the call is made, another ~8 s after the other party answered, which the Checker's hold did not
// get back). iDrive ignores our focus events while its call screen is up, but a hard key gets it off. NAV brought
// iDrive's navigation up first (user 2026-11-30: not wanted), so as after the parking assistant (2026-12-01): nbt_knob
// sends MENU (/fs/ram3/nbt-aa-hmi-key 01: iDrive's home screen), the show request follows 900 ms later; at most every
// 3 s. An iDrive key (the driver chose iDrive) ends it until the driver comes back to CarPlay / Android Auto (menu entry,
// long BACK: then it holds again, also for a call that began in iDrive); our own MENU does not count (nbt_knob).
// communication.currentCallInfo (CDS) is only logged (/fs/ram3/nbt-aa-callinfo): it did not change during a call.
const char* const kCall="/fs/ram3/nbt-aa-call";
// how long our page must have been off screen before the MENU (car 2026-12-01: after 1 s the first MENU came while
// iDrive was still bringing its call screen up, ~0.8 s after the call connection; iDrive put the call screen back over
// its menu and only the retry 3 s later worked; 2.5 s car-tested)
const long long kCallMenuAfterMs=2500;
// The phone button during a call only over CarPlay (2026-12-01; nbt_knob: /fs/ram3/nbt-aa-phone-back): iDrive, without a
// phone of its own, opens its Bluetooth connections page (user 2026-11-30). 1.2 s later, if our page has lost the
// focus: MENU, then the show request, as for the call screens.
const char* const kPhoneBack="/fs/ram3/nbt-aa-phone-back";
long long g_phoneBackAtMs=0;
// TEL on the controller ("TEL to CarPlay when BT off") in the CarPlay-only call mode: nbt_carplay asks the iPhone for
// its Phone app, and iDrive jumps to its Telephone menu (the key cannot be blocked). PHONE without a call there (the
// cluster's phone list, nbt_knob 2026-12-03): "5" with CarPlay in front, iDrive's jump taken off the same way. CarPlay hidden ("3" from nbt_knob): CarPlay to the front after the jump (MENU, then the show
// request, as for "1"). CarPlay in front ("5"): BACK as soon as our page loses the focus (iDrive's history goes
// straight back to CarPlay); not back 1.5 s later: MENU and the show request. Given up 3.5 s after the press.
long long g_phoneJumpFromMs=0,g_phoneJumpVerifyAtMs=0;
bool g_phoneJumpDone=false;
// the last PHONE / TEL press with CarPlay in front ("5"): a call starting within 3 s of it started in CarPlay, even
// while iDrive's jump has the screen (car 2026-12-03: a call dialled with PHONE from the cluster's list started during
// the jump, was taken as started in iDrive, and BACK went "back to iDrive" after it)
long long g_phoneCpPressMs=-100000;
// The screen around the iPhone's calls in the CarPlay-only call mode: ONE state per call (user 2026-12-03: the hooks
// before, each added for one case, clashed with each other and with iDrive's own reactions; the result depended on
// timing). Decided once at the call's start: where the driver was (originCp: CarPlay on screen, or iDrive).
//   During the call the call screen is CarPlay's (nbt_carplay brings it to the front at the ring). When our page loses
//   the focus without an iDrive key of the driver's: BACK if a PHONE press caused it (iDrive's jump to its Telephone
//   menu / Bluetooth page; BACK keeps iDrive's history as it was), the show request otherwise. An iDrive key of the
//   driver's (g_driverLeftMs, the leave flag): their choice, nothing more for this call except taking a PHONE jump off
//   again (BACK 1.2 s after the press, CarPlay not in front).
//   After the call (no /fs/ram3/nbt-aa-phonecall for 1 s): started in CarPlay: CarPlay stays (iDrive takes the screen
//   when our 090 ends: the show request, for 4 s). Started in iDrive: back to that screen, iDrive's own return left
//   alone; 1.2 s after the end, if a PHONE press hung up (its jump page is on top), BACK; then, if CarPlay is still in
//   front, BACK once more. The driver chose a screen: nothing.
// Every step logged ("call screen: ..."). BACK from our page: the hold state's full screen keeps BACK from iDrive, so
// the normal view first, the key 300 ms later. No 4 s focus grab of the show request during a call (its Checker would
// take the focus back on its own and put the jump page into iDrive's history). CAR-INPUT(phone-key-jump). Not
// car-tested.
const char* const kPhoneCallFlag="/fs/ram3/nbt-aa-phonecall";
struct CallScreen {
    bool on, originCp, driver, cpShown;
    long long startMs, endMs, phoneMs, lostMs, actMs, noCallMs;
    int endStep;
};
CallScreen g_cs={false,false,false,false,0,0,0,0,0,0,0};
long long g_backKeyAtMs=0,g_ownBackMs=-100000;
bool telModeOff() {   // /fs/ram3/nbt-cp-bt-mode "off" (boot.sh): the CarPlay-only call mode this boot
    char b[8]={0};
    const int fd=open("/fs/ram3/nbt-cp-bt-mode",O_RDONLY);
    if(fd<0)return false;
    const int n=read(fd,b,sizeof(b)-1);
    close(fd);
    return n>=3&&!strncmp(b,"off",3);
}
long long g_callStartMs=0,g_callEndMs=0,g_callShowMs=-100000,g_driverLeftMs=-100000,g_callShowAtMs=0,g_lostSinceMs=0;
bool g_callUp=false,g_callOverAa=false;
bool onCallInfo(void*,const bmw::BasicString<unsigned short>& v){
    cdsLog("communication.currentCallInfo","/fs/ram3/nbt-aa-callinfo",v);
    return true;
}
// Trip computer box (user 2026-11-23: a box over Android Auto instead of iDrive's split screen; nbt_decoder draws it).
// CDS properties as BMW's apps read them (names from BimmerGestalt's IDriveConnectKit, all in this HmiMain3D's CDS
// table). Car 2026-11-23: driving.averageConsumption {"averageConsumption":{"averageConsumption1":6.7,
// "averageConsumption2":7.4,"unit":1}} (2 = the trip computer's), driving.averageSpeed (the same with averageSpeed1/2),
// sensors.fuel {"fuel":{"range":833,"reserve":0,"tanklevel":52}}, sensors.temperatureExterior {"temperatureExterior":
// 11.5}, engine.temperature {"temperature":{"engine":80,"oil":73}}, engine.consumption {"consumption":0}.
// All latest values go to /fs/ram3/nbt-aa-trip, one line "name json" each, rewritten on every change (RAM); only the
// first value of each property goes to the plugin log. Trip start, duration and distance are not in CDS: nbt_knob
// reads them from the cluster (/fs/ram3/nbt-aa-tripkombi).
// Car 2026-11-23: engine.consumption is a counter (rises at idle, wraps at 65536), not a rate: nbt_decoder turns it
// into L/h, and with driving.speedActual into L/100 km.
const char* const kTripNames[]={"driving.averageConsumption","driving.averageSpeed","sensors.fuel",
    "sensors.temperatureExterior","engine.temperature","engine.consumption","driving.speedActual",
    "sensors.battery"};
const int kTrips=sizeof(kTripNames)/sizeof(kTripNames[0]);
char g_trip[kTrips][160];
bool g_tripLogged[kTrips];
template<int I> bool onTrip(void*,const bmw::BasicString<unsigned short>& v){
    cdsText(v,g_trip[I],sizeof(g_trip[I]));
    if(!g_tripLogged[I]){
        g_tripLogged[I]=true;
        char line[220];snprintf(line,sizeof(line),"CDS %s = '%s' (first value)",kTripNames[I],g_trip[I]);
        plog(line,0);
    }
    char buf[kTrips*200];size_t n=0;
    for(int i=0;i<kTrips;++i)
        if(g_trip[i][0])n+=snprintf(buf+n,sizeof(buf)-n,"%s %s\n",kTripNames[i],g_trip[i]);
    int fd=open("/fs/ram3/nbt-aa-trip.new",O_WRONLY|O_CREAT|O_TRUNC,0644);
    if(fd>=0){write(fd,buf,n);close(fd);rename("/fs/ram3/nbt-aa-trip.new","/fs/ram3/nbt-aa-trip");}
    return true;
}
bool (*const kTripFns[kTrips])(void*,const bmw::BasicString<unsigned short>&)={&onTrip<0>,&onTrip<1>,&onTrip<2>,
    &onTrip<3>,&onTrip<4>,&onTrip<5>,&onTrip<6>,&onTrip<7>};
class CdsSubscribe : public bmw::Runnable {
public:
    bmw::PluginApp* app;
    CdsSubscribe():app(0) {}
    void run() {
        if(!app)return;
        bmw::BasicString<char> g("driving.gear"),p("sensors.PDCStatus"),d("controls.headlights"),c("communication.currentCallInfo");
        bmw::BasicString<char> kp("driving.keyPosition"),hd("hmi.display");
        bmw::CdsDelegate dg={app,&onGear},dp={app,&onPdc},dd={app,&onHeadlights},dc={app,&onCallInfo};
        bmw::CdsDelegate dk={app,&onKeyPosition},dh={app,&onHmiDisplay};
        app->cdsAddPropertyChangedEventHandler(g,0,dg);
        app->cdsAddPropertyChangedEventHandler(p,0,dp);
        app->cdsAddPropertyChangedEventHandler(d,0,dd);
        app->cdsAddPropertyChangedEventHandler(c,0,dc);
        app->cdsAddPropertyChangedEventHandler(kp,0,dk);
        app->cdsAddPropertyChangedEventHandler(hd,0,dh);
        for(int i=0;i<kTrips;++i){
            bmw::BasicString<char> t(kTripNames[i]);
            bmw::CdsDelegate dt={app,kTripFns[i]};
            app->cdsAddPropertyChangedEventHandler(t,0,dt);
        }
        plog("CDS handlers for driving.gear, sensors.PDCStatus, controls.headlights, communication.currentCallInfo, driving.keyPosition, hmi.display and the trip computer registered",0);
    }
};
CdsSubscribe g_cds;
// HMI thread, every 250 ms once started: titles and texts by the phone, show requests
class TargetPoll : public bmw::Runnable {
public:
    bmw::PluginApp* app; Entry* e; bool active;
    TargetPoll():app(0),e(0),active(false) {}
    void start() { if(!active&&app){active=true;app->post(this,0);} }
    void run();
};
struct BoxSlot { Entry* e; int i; };
class Entry : public bmw::Runnable {
public:
    BoxSlot boxSlots[kBoxCount];
    bmw::PluginApp* app;
    bool stopping, polling, running;
    unsigned focusMask, visibleMask, menuMask;   // menuMask: our menu pages with the focus (1 menu, 2 settings, 4 advanced, 8 reset)
    unsigned shownText, shownListenText, shownTitle, shownNavText; int shownBox[kBoxCount], shownListen, shownListenEnabled;
    long window; unsigned holds, ignoredHolds; long lastSideHold, lastAutoHold; long long lastSideHoldMs, lastHoldMs, lastFocusMs, lastBoxMs;
    Checker checker;
    Verifier verifier;
    BackTo back, backAdvanced;   // to page 40 (after Reset), to page 42 (after Reboot: No)
    TargetPoll target;
    KeyWatch keyWatch;
    HoldSlot slots[kHoldCount];
    Entry():back(2,"back to the settings page (BACK), there"),
            backAdvanced(4,"back to the advanced page (BACK), there"),app(0),stopping(false),polling(false),running(false),focusMask(0),visibleMask(0),menuMask(0),
            shownText(0),shownListenText(0),shownTitle(0),shownNavText(0),shownListen(-1),shownListenEnabled(-1),window(0),holds(0),ignoredHolds(0),lastSideHold(0),lastAutoHold(0),lastSideHoldMs(-100000),lastHoldMs(-100000),lastFocusMs(0),lastBoxMs(-100000),showUntilMs(0),showRetryAtMs(0),evIdx(kEvPoolCount-1),evUses(kEvPoolUses),evIgnoredSeen(0),opened(false) {
        checker.e=this; verifier.e=this; target.e=this; keyWatch.e=this; back.e=this; backAdvanced.e=this;
        for(unsigned i=0;i<kHoldCount;++i){slots[i].e=this;slots[i].idx=i;}
        for(int i=0;i<kBoxCount;++i){shownBox[i]=-1;boxSlots[i].e=this;boxSlots[i].i=i;}
    }
    bool holdFocused() const { return focusMask!=0; }
    bool holdVisible() const { return visibleMask!=0; }
    void check(unsigned delay) { if(!checker.pending&&!stopping&&app){checker.pending=true;app->post(&checker,delay);} }
    // 5 s (car 2026-11-08: with the focus in the split screen iDrive gave it back only after ~4.4 s; 2.5 s hid the picture
    // in between)
    void verify() { if(!verifier.pending&&!stopping&&app){verifier.pending=true;app->post(&verifier,5000);} }
    // counted=false: a show request and its one follow-up (NAV key, parking assistant, AUX): one per driver action, so
    // they do not use up the loop guard (car 2026-11-18: a few NAV presses -> "refused by loop guard" for a minute)
    void hold(const char* why,bool counted=true) {
        // review 2026-11-09: on every entry with Android Auto running the checker (+30 ms) and the status poll (+50 ms)
        // each sent the event, 50 ms apart and in the middle of iDrive's page transition; in the log of 2026-11-09 the
        // first ignored event was exactly such a pair. One event per second at most.
        if(g_pdcActive){plog("hold skipped: parking assistant on");touch(kHidden);return;}
        const long long tm=now_ms();
        if(tm-lastHoldMs<1000){plog("hold skipped (one was just sent)");return;}
        lastHoldMs=tm;lastAutoHold=now_s();
        long t=now_s();
        if(t-window>=60){window=t;holds=0;}
        if(counted&&++holds>10){plog("hold refused by loop guard (10/min)");touch(kHidden);return;}
        // car 2026-11-09: iDrive sometimes ignores 52 for the rest of the drive (entry page shown, picture hidden): after
        // an ignored attempt the next one uses 54 (to hold state 13), then 52 again, ...
        if(!opened){   // no page of ours had the focus since the HMI start: open the app first (kEvOpenApp)
            plog(why,(int)holds);
            plog("  app not opened yet since the HMI start: action event",(int)kEvOpenApp);
            app->triggerEvent(kEvOpenApp);
            verify();
            return;
        }
        if(ignoredHolds!=evIgnoredSeen){evIgnoredSeen=ignoredHolds;evUses=kEvPoolUses;}   // ignored: next event
        if(evUses>=kEvPoolUses){evIdx=(evIdx+1)%kEvPoolCount;evUses=0;}
        ++evUses;
        const unsigned ev=kEvPoolFirst+evIdx;
        plog(why,(int)holds);
        plog("  focus event",(int)ev);
        plog("  ms since the last focus change",(int)(tm-lastFocusMs>100000?100000:tm-lastFocusMs));
        app->triggerEvent(ev);
        verify();
    }
    // "Listen to audio": the main source is Android Auto's / CarPlay's (nbt_knob's files)
    static bool onAaSource() {
        char a[16]={0},b[16]={0};
        int fd=open("/fs/ram3/nbt-aa-source",O_RDONLY);if(fd<0)return false;
        read(fd,a,sizeof(a)-1);close(fd);
        fd=open("/fs/ram3/nbt-aa-auxsource",O_RDONLY);
        if(fd>=0){read(fd,b,sizeof(b)-1);close(fd);}else strcpy(b,"00bb");
        return strtoul(a,0,16)==strtoul(b,0,16)&&strncmp(a,"none",4)!=0;
    }
    // the menu pages' models: each only when it changed
    void showModels(bool force) {
        if(force){shownListenText=shownNavText=0;shownListen=shownListenEnabled=-1;for(int i=0;i<kBoxCount;++i)shownBox[i]=-1;}
        const unsigned lt=g_phoneKind==2?kTxtListenCarPlay:g_phoneKind==1?kTxtListenAndroid:kTxtListenAny;
        if(lt!=shownListenText){bmw::TextID tl(lt);app->updateModel(kListenTextModel,tl);shownListenText=lt;}
        const unsigned nt=g_phoneKind==2?kTxtNavCarPlay:g_phoneKind==1?kTxtNavAndroid:kTxtNavAny;
        if(nt!=shownNavText){bmw::TextID tn(nt);app->updateModel(kNavTextModel,tn);shownNavText=nt;}
        for(int i=0;i<kBoxCount;++i){
            const int v=flagSet(kBoxes[i].flag)==kBoxes[i].tickedWhenSet?1:0;
            if(v!=shownBox[i]){app->updateModel(kBoxes[i].model,v!=0);shownBox[i]=v;}
        }
        const int listen=running&&onAaSource()?1:0;
        if(listen!=shownListen){app->updateModel(kListenModel,listen!=0);shownListen=listen;}
        const int en=running?1:0;
        if(en!=shownListenEnabled){
            static bmw::Parcel* yes=new bmw::Parcel(true);
            static bmw::Parcel* no=new bmw::Parcel(false);
            app->setProperty(kListenButton,kPropEnabled,en?*yes:*no);
            shownListenEnabled=en;
        }
    }
    // the hold state's view at its focus: full screen, with or without a session (user 2026-12-04: the page without a
    // session looked different in normal view; one look for every status). The hidden flag cleared either way, so
    // nbt_knob handles MENU / BACK as on the picture (full screen keeps them from iDrive: KeyWatch's normal view and the
    // key sent again; a short BACK without a session goes to iDrive that way too, nbt_knob).
    void holdView(const char* why) {
        static bmw::Parcel* on=new bmw::Parcel(true);
        app->setProperty(kHoldState,kTuiFullscreenProperty,*on);
        if(!g_pdcActive)unlink(kHidden);
        plog(why,running?1:0);
    }
    // HMI thread, every 500 ms while one of our pages has the focus: status text, the settings' models
    void run() {
        if(stopping||!app){polling=false;return;}
        if(!holdFocused()&&!menuMask){polling=false;return;}
        unsigned text=readStatus(&running);
        if(text!=shownText){
            bmw::TextID th(holdText(text));app->updateModel(kHoldStatusModel,th);
            shownText=text;
        }
        showModels(false);
        app->post(this,500);
    }
    void startPolling(unsigned delay) { if(!polling&&!stopping){polling=true;app->post(this,delay);} }
    // pages 40 (settings), 42 (advanced), 44 (reset): models up to date while one is on screen
    static bool menuFocusBit(Entry* e,const bmw::Parcel& p,unsigned bit,const char* what) {
        bool focused=false;p.readBool(focused);
        if(focused)e->menuMask|=bit; else e->menuMask&=~bit;
        e->lastFocusMs=now_ms();
        e->target.start();
        plog(what,focused);
        if(focused)e->opened=true;
        if(focused&&!e->stopping){
            e->showModels(true);
            e->startPolling(50);
        }
        return true;
    }
    static bool settingsFocus(void* self,const bmw::Parcel& p) { return menuFocusBit(static_cast<Entry*>(self),p,2,"settings focus"); }
    static bool advancedFocus(void* self,const bmw::Parcel& p) { return menuFocusBit(static_cast<Entry*>(self),p,4,"advanced focus"); }
    static bool resetFocus(void* self,const bmw::Parcel& p) { return menuFocusBit(static_cast<Entry*>(self),p,8,"reset page focus"); }
    // a checkbox (raAction): flip its flag, tick it as the flag now says (one press per 300 ms)
    static bool boxAction(void* self,const bmw::Parcel&) {
        BoxSlot* slot=static_cast<BoxSlot*>(self);
        Entry* e=slot->e;
        const Box& b=kBoxes[slot->i];
        const long long tm=now_ms();
        if(tm-e->lastBoxMs<300){plog("checkbox ignored: pressed just before",(int)b.action);return true;}
        e->lastBoxMs=tm;
        flagWrite(b.flag,!flagSet(b.flag));
        if(b.flag==kFlagPanelAuto){   // "Show info overlay": the start of every session and the one running now
            if(flagSet(b.flag)){unlink("/fs/ram3/nbt-aa-panel-page2");unlink("/fs/ram3/nbt-aa-panel-off");}
            else touch("/fs/ram3/nbt-aa-panel-off");
        }
        plog("checkbox, action",(int)b.action);
        plog("  ticked now",flagSet(b.flag)==b.tickedWhenSet?1:0);
        e->showModels(false);
        return true;
    }
    // "Listen to audio": nbt_knob switches the source and starts the music
    static bool listenAction(void* self,const bmw::Parcel&) {
        Entry* e=static_cast<Entry*>(self);
        readStatus(&e->running);
        plog("listen to audio, session running",e->running?1:0);
        if(e->running)touch("/fs/ram3/nbt-aa-listen");
        e->showModels(true);
        if(e->running&&!e->shownListen)e->app->updateModel(kListenModel,true);   // ticked at once, nbt_knob follows
        return true;
    }
    // the TerminalUI hold state's action: the controller events iDrive gives the state (see kTuiAction)
    static bool openAppAction(void* self,const bmw::Parcel&) {   // combinedAction 727 ran (kEvOpenApp)
        (void)self;
        plog("app opened by the action event (combined action ran)",0);
        return true;
    }
    static bool tuiAction(void* self,const bmw::Parcel&) {
        static int count=0;
        (void)self;
        if(++count<=50||count%100==0)plog("TerminalUI action, count",count);
        return true;
    }
    // "Reset values": Yes = every setting to its default; both back to page 40
    static bool resetYes(void* self,const bmw::Parcel&) {
        Entry* e=static_cast<Entry*>(self);
        char path[128];
        for(int i=0;i<kFlags;++i){pkgPath(kFlagFile[i],path,sizeof(path));unlink(path);}
        for(size_t i=0;i<sizeof(kOldFlags)/sizeof(kOldFlags[0]);++i){pkgPath(kOldFlags[i],path,sizeof(path));unlink(path);}
        plog("settings reset to their defaults",0);
        e->showModels(true);
        e->back.go(300);
        return true;
    }
    static bool resetNo(void* self,const bmw::Parcel&) {
        Entry* e=static_cast<Entry*>(self);
        plog("settings reset: no",0);
        e->back.go(300);
        return true;
    }
    // "Reboot": No = back to page 42 (Yes is the XML's hmiAction to page 34)
    static bool rebootNo(void* self,const bmw::Parcel&) {
        Entry* e=static_cast<Entry*>(self);
        plog("reboot: no",0);
        e->backAdvanced.go(300);
        return true;
    }
    long long showUntilMs;   // a show request was handled: until then, a lost focus is taken back once (Checker)
    // car 2026-11-18: iDrive ignores every second focus event (after one that took, the next is ignored; after an ignored
    // one, the other event number takes). A show request's event is checked ~1.1 s later (TargetPoll) and, not taken,
    // sent again at once with the other number instead of hiding after the Verifier's 5 s. Once: the retry itself gets
    // no retry (car 2026-11-18: retrying the retry sent an event every 1.26 s for as long as iDrive ignored them all).
    long long showRetryAtMs;
    unsigned evIdx,evUses,evIgnoredSeen;   // focus event pool (kEvPoolFirst..): current event, its uses, ignoredHolds seen
    bool opened;                           // one of our pages had the focus since the HMI start (kEvOpenApp)
    void showHold(const char* why,bool retry=true) {
        const long long before=lastHoldMs;
        hold(why,false);
        if(retry&&lastHoldMs!=before)showRetryAtMs=lastHoldMs+1100;   // only when an event actually went out
    }
    static bool holdFocus(void* self,const bmw::Parcel& p) {
        HoldSlot* s=static_cast<HoldSlot*>(self); Entry* e=s->e;
        bool focused=false;p.readBool(focused);
        if(focused)e->focusMask|=1u<<s->idx; else e->focusMask&=~(1u<<s->idx);
        e->lastFocusMs=now_ms();
        plog(focused?"hold focus 1, level":"hold focus 0, level",(int)s->idx);
        e->target.start();
        if(focused){
            e->opened=true;
            // back on CarPlay / Android Auto during a call (user 2026-12-01: the driver's own way back, the menu entry or a
            // long BACK, after an iDrive key had ended it for this call, or a call that began in iDrive): iDrive's call
            // screens are sent back again from now on, as for a call that began over CarPlay / Android Auto
            if(g_callUp&&!g_callOverAa){
                g_callStartMs=now_ms();g_callOverAa=true;
                plog("call: CarPlay / Android Auto on screen again: iDrive's call screens are sent back again",0);
            }
            unlink(kLeave);touch(kRequest);e->ignoredHolds=0;   // the phone for us now (gate-on: it waits for this)
            if(readStatus(&e->running)==kTxtServiceDown)launchService();   // service not running: start it now
            e->holdView(e->running?"hold state: focus, full screen, picture shown":"hold state: focus, full screen, no session (status)");
            e->startPolling(50);
            unlink(kTuiKey);   // a key from before this focus does not count
            e->keyWatch.start();
        }
        else {
            if(access(kHidden,F_OK)!=0)g_aaLeftMs=now_ms();   // lost the focus with the picture on screen
            e->check(150);             // decide after the HMI has finished its transition (see Checker)
        }
        return true;
    }
    static bool holdVisibility(void* self,const bmw::Parcel& p) {
        HoldSlot* s=static_cast<HoldSlot*>(self); Entry* e=s->e;
        bool visible=false;p.readBool(visible);
        if(visible)e->visibleMask|=1u<<s->idx; else e->visibleMask&=~(1u<<s->idx);
        return true;
    }
};
// Decoder mode at boot (car 2026-11-20): shown before about 34-40 s of uptime, nbt_decoder's window stalls for good
// (docs/DECODER.md, Boot). Only nbt_knob's "start at boot" waited; NAV at 33.5 s brought the picture up at 34.6 s and
// iDrive's own screen stayed. Every show request now waits until decoder.showdelay (default 40) s of uptime: the request
// file stays and is taken by the first poll after that.
bool showTooEarly() {
    if(access("/fs/ram3/nbt-aa-native/decoder.mode",F_OK)!=0)return false;
    static long minUp=-1;
    if(minUp<0){
        minUp=40;
        if(FILE* d=fopen("/var/opt/hmi/data/rw/NbtAndroidAutoRT/decoder.showdelay","r")){
            long v;
            if(fscanf(d,"%ld",&v)==1&&v>=0&&v<=300)minUp=v;
            fclose(d);
        }
    }
    if(now_s()>=minUp)return false;
    static bool told=false;
    if(!told){told=true;plog("show request held until this many s of uptime (decoder mode)",(int)minUp);}
    return true;
}
// see CallScreen
void csBack(Entry* e,long long now,const char* why) {
    if(e->holdFocused()){
        static bmw::Parcel* off=new bmw::Parcel(false);
        e->app->setProperty(kHoldState,kTuiFullscreenProperty,*off);   // full screen keeps BACK from iDrive
        g_backKeyAtMs=now+300;
    } else g_backKeyAtMs=now;
    e->showUntilMs=0;
    g_cs.actMs=now;
    plog(why,0);
}
void callScreenStep(Entry* e,long long now,bool running) {
    const bool call=access(kPhoneCallFlag,F_OK)==0;
    const bool focused=e->holdFocused();
    if(call&&!g_cs.on){
        if(!running||!telModeOff())return;
        g_cs=CallScreen();
        const bool cpPress=!focused&&now-g_phoneCpPressMs<3000;   // iDrive's PHONE jump over CarPlay, see g_phoneCpPressMs
        g_cs.on=true;g_cs.originCp=focused||cpPress;g_cs.cpShown=g_cs.originCp;g_cs.startMs=now;
        if(cpPress)plog("call screen: iDrive has the screen, but PHONE was pressed over CarPlay just before",0);
        unlink(kLeave);   // an iDrive key from before the call is not a choice made during it
        plog(focused?"call screen: call started in CarPlay (CarPlay stays after it)":
                     "call screen: call started in iDrive (back to that screen after it)",0);
    }
    if(!g_cs.on)return;
    if(!g_cs.driver&&(g_driverLeftMs>g_cs.startMs||(!focused&&access(kLeave,F_OK)==0))){
        g_cs.driver=true;
        plog("call screen: the driver chose another screen: left as it is (PHONE jumps still taken off)",0);
    }
    if(focused&&!g_cs.driver)g_cs.cpShown=true;
    if(g_backKeyAtMs)return;   // a BACK of ours on its way: judge after it
    const bool phoneRecent=g_cs.phoneMs&&now-g_cs.phoneMs<2500;
    if(call){
        g_cs.noCallMs=0;
        if(g_cs.driver||!g_cs.cpShown){   // CarPlay not the call's screen: only a PHONE jump taken off again
            if(g_cs.phoneMs&&now-g_cs.phoneMs>=1200){
                g_cs.phoneMs=0;
                if(running&&!focused&&!g_pdcActive)csBack(e,now,"call screen: PHONE jump taken off (BACK)");
            }
            return;
        }
        if(running&&!focused&&!g_pdcActive){
            if(!g_cs.lostMs)g_cs.lostMs=now;
            if(now-g_cs.lostMs>=300&&now-g_cs.actMs>=1500){
                if(phoneRecent){g_cs.phoneMs=0;csBack(e,now,"call screen: PHONE jump over CarPlay: BACK to CarPlay");}
                else{g_cs.actMs=now;touch(kShowRequest);plog("call screen: iDrive took the screen during the call: CarPlay back",0);}
            }
        } else g_cs.lostMs=0;
        return;
    }
    // the call is over
    if(!g_cs.noCallMs){g_cs.noCallMs=now;return;}
    if(now-g_cs.noCallMs<1000)return;
    if(!g_cs.endMs){
        g_cs.endMs=now;g_cs.endStep=0;g_cs.lostMs=0;
        plog(g_cs.driver?"call screen: call over, the driver's screen left as it is":
             g_cs.originCp?"call screen: call over, CarPlay stays":"call screen: call over, back to the screen in iDrive",0);
    }
    const long long age=now-g_cs.endMs;
    if(g_cs.driver){
        if(g_cs.phoneMs&&now-g_cs.phoneMs>=1200){
            g_cs.phoneMs=0;
            if(running&&!focused&&!g_pdcActive)csBack(e,now,"call screen: PHONE jump taken off (BACK)");
        }
        if(age>=3000)g_cs.on=false;
        return;
    }
    if(g_cs.originCp){   // CarPlay stays: iDrive's return when our 090 ended (or a PHONE jump) undone
        if(running&&!focused&&!g_pdcActive&&now-g_cs.actMs>=1500){
            if(phoneRecent){g_cs.phoneMs=0;csBack(e,now,"call screen: PHONE jump at the hang-up: BACK to CarPlay");}
            else{g_cs.actMs=now;touch(kShowRequest);plog("call screen: iDrive took the screen at the call's end: CarPlay back",0);}
        }
        if(age>=4000){g_cs.on=false;plog(focused?"call screen: done, CarPlay in front":"call screen: done",0);}
        return;
    }
    // started in iDrive: back to that screen
    if(g_cs.endStep==0&&age>=1200){
        g_cs.endStep=1;
        if(g_cs.phoneMs&&g_cs.phoneMs>g_cs.startMs&&now-g_cs.phoneMs<5000&&running&&!focused&&!g_pdcActive){
            g_cs.phoneMs=0;
            csBack(e,now,"call screen: hung up with PHONE: its jump page taken off (BACK)");
            return;
        }
    }
    if(g_cs.endStep==1&&now-g_cs.actMs>=1200){
        g_cs.endStep=2;
        if(running&&focused&&!g_pdcActive)csBack(e,now,"call screen: CarPlay still in front: BACK to the screen in iDrive");
        else plog("call screen: iDrive is back on its screen",0);
    }
    if(g_cs.endStep==2&&now-g_cs.actMs>=1500)g_cs.on=false;
}

void TargetPoll::run() {
    if(!app||!e||e->stopping){active=false;return;}
    bool running=false;
    readStatus(&running);
    {
        const unsigned title=g_phoneKind==2?kTxtTitleCarPlay:g_phoneKind==1?kTxtTitleAndroid:kTxtTitleAny;
        if(title!=e->shownTitle){
            bmw::TextID tt(title);app->updateModel(kTitleModel,tt);e->shownTitle=title;
            bmw::TextID ts(g_phoneKind==2?kTxtSettingsCarPlay:g_phoneKind==1?kTxtSettingsAndroid:kTxtSettings);
            app->updateModel(kOptionSettingsModel,ts);
            bmw::TextID th(g_phoneKind==2?kTxtHintCarPlay:g_phoneKind==1?kTxtHintAndroid:kTxtHintAny);
            app->updateModel(kHintModel,th);
        }
    }
    {   // after the parking assistant (see g_pdcFromAa): iDrive comes back into our app by itself, on the hold state
        const long long now=now_ms();
        if(g_pdcBack){
            g_pdcBack=false;
            // already back on the hold page (its focus came before the parking assistant's off; with the focus after it,
            // holdFocus shows the picture): the picture again
            if(running&&e->holdFocused()){if(unlink(kHidden)==0)plog("parking assistant off: iDrive is back on our page by itself, picture shown",0);}
            else if(running){
                g_pdcReturnUntil=now+6000;
                plog("parking assistant off: waiting for iDrive to bring our page back",0);
            }
        }
        if(g_pdcReturnUntil&&(e->holdFocused()||now>g_pdcReturnUntil)){
            plog(e->holdFocused()?"parking assistant off: iDrive brought our page back":
                 "parking assistant off: iDrive did not bring our page back within 6 s",0);
            g_pdcReturnUntil=0;
        }
    }
    {   // iDrive's call screens (see kCall)
        const long long now=now_ms();
        const bool up=access(kCall,F_OK)==0;
        if(up!=g_callUp){
            g_callUp=up;
            plog(up?"call: connection 090 up":"call: connection 090 gone",0);
            if(up){
                g_callStartMs=now;
                g_callOverAa=running&&(access(kHidden,F_OK)!=0||now-g_aaLeftMs<3000);
                if(g_callOverAa)plog("call over Android Auto: iDrive's call screens are sent back until 6 s after it",0);
            }
            else g_callEndMs=now;
        }
        if(running&&!e->holdFocused()){if(!g_lostSinceMs)g_lostSinceMs=now;}
        else g_lostSinceMs=0;
        {
            char pb[8]={0};
            const int pfd=open(kPhoneBack,O_RDONLY);
            if(pfd>=0){read(pfd,pb,sizeof(pb)-1);close(pfd);}
            if(unlink(kPhoneBack)==0&&running){
                if(pb[0]=='6'){   // PHONE during the iPhone's call: see CallScreen
                    g_cs.phoneMs=now;e->showUntilMs=0;
                    plog("call screen: PHONE pressed (iDrive jumps to its Telephone menu / Bluetooth page)",0);
                }
                else if(pb[0]=='5'){g_phoneJumpFromMs=now;g_phoneCpPressMs=now;g_phoneJumpDone=false;plog("TEL / phone button, CarPlay in front: BACK after iDrive's jump",0);}
                else if(pb[0]=='3'){g_phoneBackAtMs=now+1200;plog("TEL / phone button: CarPlay's Phone app, CarPlay to the front in 1.2 s",0);}
                else{g_phoneBackAtMs=now+1200;plog("phone button, call only over CarPlay: back to CarPlay in 1.2 s",0);}
            }
        }
        if(g_phoneJumpFromMs){
            const long long age=now-g_phoneJumpFromMs;
            if(!g_phoneJumpDone&&age<=2000&&running&&!e->holdFocused()&&!g_pdcActive){
                g_phoneJumpDone=true;
                touch(kHidden);
                unlink(kLeave);
                if(now<e->showUntilMs)plog("phone button: our page lost the focus, a show request is still active (it takes the focus back), ms",(int)age);
                else{
                    g_backKeyAtMs=now;   // our page has no focus: no normal view needed
                    plog("phone button: our page lost the focus (iDrive's jump), ms after the press -> BACK to CarPlay",(int)age);
                }
                g_phoneJumpVerifyAtMs=now+1500;
            }else if(age>=3500){
                g_phoneJumpFromMs=0;
                if(e->holdFocused())plog(g_phoneJumpDone?"phone button: CarPlay back":"phone button: no jump seen, CarPlay stayed",0);
                else plog("phone button: CarPlay not back 3.5 s after the press: given up",0);
            }
        }
        if(g_phoneBackAtMs&&now>=g_phoneBackAtMs){
            g_phoneBackAtMs=0;
            if(running&&!e->holdFocused()&&!g_pdcActive){
                touch(kHidden);
                unlink(kLeave);
                touch(kShowRequest);   // no MENU first any more (2026-12-04, OnlineServices: see the parking assistant)
                plog("phone button: iDrive's page over CarPlay -> show request",0);
            }
            else plog("phone button: our page still focused, nothing to do",0);
        }
        if(g_phoneJumpVerifyAtMs&&now>=g_phoneJumpVerifyAtMs){
            g_phoneJumpVerifyAtMs=0;
            if(e->holdFocused())plog("phone button: CarPlay back after BACK",0);
            else if(running&&!g_pdcActive){   // BACK did not land on CarPlay: the show request (no MENU first since 2026-12-04)
                touch(kShowRequest);
                plog("phone button: CarPlay not back after BACK -> show request",0);
            }
        }
        callScreenStep(e,now,running);
        if(g_backKeyAtMs&&now>=g_backKeyAtMs){
            g_backKeyAtMs=0;
            int fd=open("/fs/ram3/nbt-aa-hmi-key",O_WRONLY|O_CREAT|O_TRUNC,0644);
            if(fd>=0){write(fd,"02\n",3);close(fd);}
            g_ownBackMs=now;
            plog("BACK to iDrive (nbt_knob sends it)",0);
        }
        if(g_callShowAtMs&&now>=g_callShowAtMs){g_callShowAtMs=0;touch(kShowRequest);plog("call screen: show request after the MENU",0);}
        if(g_callOverAa){
            if(g_driverLeftMs>g_callStartMs){g_callOverAa=false;g_callShowAtMs=0;plog("call screen: the driver chose iDrive",0);}
            else if(!g_callUp&&now-g_callEndMs>6000){g_callOverAa=false;plog("call screens: over",0);}
            else if(running&&!g_pdcActive&&g_lostSinceMs&&now-g_lostSinceMs>=kCallMenuAfterMs&&now-g_callShowMs>=3000){
                g_callShowMs=now;
                touch(kHidden);   // the call screen is on screen
                unlink(kLeave);
                int fd=open("/fs/ram3/nbt-aa-hmi-key",O_WRONLY|O_CREAT|O_TRUNC,0644);
                if(fd>=0){write(fd,"01\n",3);close(fd);}
                g_callShowAtMs=now+900;
                plog("call screen over Android Auto -> MENU to iDrive",0);
            }
        }
    }
    // the display / key state changed (see g_powerChangeMs): iDrive's pages over the picture the driver had
    {
    const long long now=now_ms();
    if(running&&e->holdFocused())g_lastWantMs=now;
    if(g_powerChangeMs){
        if(now-g_powerChangeMs>12000){
            g_powerChangeMs=0;
            plog(g_powerShows?"display / key state: window over, the picture brought back this many times":"display / key state: window over, nothing to do",g_powerShows);
        }else if(running&&!e->holdFocused()&&!g_pdcActive&&!g_cs.on&&g_lastWantMs>0&&g_lastWantMs>g_driverLeftMs&&
                 access(kLeave,F_OK)!=0&&g_powerShows<3&&now-g_powerShowMs>=2000&&access(kShowRequest,F_OK)!=0){
            ++g_powerShows;g_powerShowMs=now;
            touch(kShowRequest);
            plog("display / key state: iDrive's page over the picture the driver had -> show request",(int)(now-g_powerChangeMs));
        }
    }
    }
    char showWhy[8]={0};
    if(access(kShowRequest,F_OK)==0&&!showTooEarly()){
        const int sfd=open(kShowRequest,O_RDONLY);
        if(sfd>=0){if(read(sfd,showWhy,sizeof(showWhy)-1)<0)showWhy[0]=0;close(sfd);}
    }
    if(access(kShowRequest,F_OK)==0&&!showTooEarly()&&unlink(kShowRequest)==0){
        if(!strncmp(showWhy,"call",4))plog("call screen: the ring brings CarPlay to the front",0);
        // NAV (car 2026-11-18): iDrive opens its navigation ~1.3 s after the key, after the show request has already
        // brought Android Auto back, and so took the screen again; with Android Auto already on screen (NAV pressed in
        // Android Auto) it always did. For 4 s the Checker takes the focus back once more. Not during an iPhone call
        // in the CarPlay-only call mode: the call screen's state does that (CallScreen).
        if(running)e->showUntilMs=g_cs.on?0:now_ms()+4000;
        unlink(kLeave);                    // an iDrive key from before this request (written also while hidden)
        if(!running)plog("show request ignored: Android Auto not running",0);
        else if(e->holdFocused()){
            if(!g_pdcActive&&unlink(kHidden)==0)plog("show request: page still focused, picture shown again",0);
            else plog("show request: already on screen",0);
        }
        else e->showHold("show request");
    }

    if(e->showRetryAtMs&&now_ms()>=e->showRetryAtMs){
        e->showRetryAtMs=0;
        // the driver left Android Auto with an iDrive key in between (car 2026-11-18: RADIO right after NAV was pulled
        // back): no retry, no follow-up
        if(access(kLeave,F_OK)==0){e->showUntilMs=0;plog("show request retry dropped: Android Auto left",0);}
        else if(running&&!e->holdFocused()){
            ++e->ignoredHolds;                                     // next event: the other number
            e->showHold("show request not taken -> other focus event",false);
        }
    }
    app->post(this,250);   // 250 ms: show requests (NAV key, parking assistant) take effect quickly
}
void KeyWatch::start() { if(!pending&&e&&e->app&&!e->stopping){pending=true;e->app->post(this,100);} }
void KeyWatch::run() {
    pending=false;
    if(!e||e->stopping||!e->app||!e->holdFocused())return;
    if(unlink(kTuiKey)==0){
        static bmw::Parcel* off=new bmw::Parcel(false);
        e->app->setProperty(kHoldState,kTuiFullscreenProperty,*off);
        touch(kRekey);
        plog("TerminalUI: MENU or a long BACK, normal view, nbt_knob sends the key again",0);
    }
    start();
}

void Checker::run() {
    pending=false;
    if(!e||e->stopping||!e->app||e->holdFocused())return;    // BACK only climbed one hold level: nothing to do
    readStatus(&e->running);
    if(unlink(kLeave)==0){plog("check: leave key");g_driverLeftMs=now_ms();touch(kHidden);e->showUntilMs=0;e->showRetryAtMs=0;return;}
    if(e->running&&now_ms()<e->showUntilMs){
        const long long wait=1000-(now_ms()-e->lastHoldMs);       // hold() sends at most one event per second
        if(wait>0){e->check((unsigned)wait+50);plog("check: focus taken after a show request, hold in ms",(int)wait);return;}
        e->showUntilMs=0;
        e->showHold("check: focus taken after a show request (NAV: iDrive navigation) -> hold");
        return;
    }
    plog("check: page left");
    touch(kHidden);                                        // the page was left: hide the picture
}
void Verifier::run() {
    pending=false;
    if(!e||e->stopping||!e->app||e->holdFocused())return;
    plog("verify: no hold state focused -> hide");
    ++e->ignoredHolds;
    touch(kHidden);
}
void BackTo::run() {
    if(!app)return;
    if(checking){
        checking=false;
        plog(name,e&&(e->menuMask&bit)?1:0);
        return;
    }
    int fd=open("/fs/ram3/nbt-aa-hmi-key",O_WRONLY|O_CREAT|O_TRUNC,0644);
    if(fd>=0){if(write(fd,"02\n",3)!=3){}close(fd);}
    checking=true;
    app->post(this,1200);
}

// --- "Restart system" (moved from the NbtReboot plugin, 2026-11-12) ---------------------------------------------------
// Page 33 asks ("Reboot head unit now?", grey as page 44's question), Yes leads to the inert page 34, No back to page 42. When page 34 gets the focus,
// nbt_reset from the package sends UDS 11 01 (hardReset) to the head unit through the gateway's HSFZ port, the same
// request as Tool32's STEUERGERAETE_RESET (car 2026-11-12: accepted, the head unit rebooted). No HMI process is touched.
// Guards (the HMI may restore the last page after a reboot, which must never restart the head unit again):
//   - nothing within the first 30 s after boot (kept here: a mistake would be a reboot loop)
//   - only when page 33 got the focus less than 2 minutes before (the driver opened it and pushed the button)
//   - at most one start per 30 s (lifted again when the attempt failed)
// Page 34 says why nothing happens: a guard's reason, or nbt_reset's result. nbt_reset runs through /bin/sh, which
// writes its exit code to /fs/ram3/nbt-reboot.rc; a Runnable on the HMI thread polls that file every 500 ms for 20 s.
// The gateway address comes from the file "gateway" in the package (one line, e.g. 169.254.102.32); without it
// nbt_reset tries the HSFZ broadcast. nbt_reset's output: /fs/ram3/nbt-reboot.log.
const unsigned kSysAskState=33, kSysGoState=34, kSysModel=85;
enum { kTxtSysRestarting=24, kTxtSysTooEarly=25, kTxtSysRunning=26, kTxtSysOpenAgain=27, kTxtSysNoGateway=28,
       kTxtSysRefused=29, kTxtSysNoAnswer=30 };
const char* const kSysRc="/fs/ram3/nbt-reboot.rc";
const char* const kSysLog="/fs/ram3/nbt-reboot.log";
const char* const kSysTool="/var/opt/hmi/data/rw/NbtAndroidAutoRT/nbt_reset";
const char* const kSysGatewayFile="/var/opt/hmi/data/rw/NbtAndroidAutoRT/gateway";
const long kSysBootGuard=30, kSysAskWindow=120, kSysRepeatGuard=30;
long g_sysAsk=-100000, g_sysLastRun=-100000;
bmw::PluginApp* g_sysApp=0;
void sysShow(unsigned text) { if(g_sysApp){bmw::TextID tx(text);g_sysApp->updateModel(kSysModel,tx);} }

// first line of the gateway file, digits and dots only; empty if missing
void sysGateway(char* out,size_t size) {
    out[0]=0;
    int fd=open(kSysGatewayFile,O_RDONLY);
    if(fd<0)return;
    char buf[32]; ssize_t n=read(fd,buf,sizeof(buf)-1); close(fd);
    if(n<=0)return;
    size_t i=0;
    while(i<(size_t)n&&i+1<size&&((buf[i]>='0'&&buf[i]<='9')||buf[i]=='.')){out[i]=buf[i];++i;}
    out[i]=0;
}

bool sysRunReset() {
    char gw[20]; sysGateway(gw,sizeof(gw));
    int out=open(kSysLog,O_WRONLY|O_CREAT|O_APPEND,0644);
    int nul=open("/dev/null",O_RDWR);
    if(nul<0){if(out>=0)close(out);return false;}
    int fdmap[3]={nul,out>=0?out:nul,out>=0?out:nul};
    struct inheritance inh;
    memset(&inh,0,sizeof(inh));
    inh.flags=SPAWN_SETGROUP|SPAWN_SETSIGDEF|SPAWN_SETSIGMASK|SPAWN_NOZOMBIE;
    inh.pgroup=SPAWN_NEWPGROUP;
    sigfillset(&inh.sigdefault);
    sigemptyset(&inh.sigmask);
    // through /bin/sh only to get the exit code into kSysRc (gw: digits and dots only, see sysGateway)
    char cmd[256];
    snprintf(cmd,sizeof(cmd),"%s %s; echo $? > %s",kSysTool,gw,kSysRc);
    char* argv[]={(char*)"/bin/sh",(char*)"-c",cmd,0};
    // the HMI's own environment: its LD_LIBRARY_PATH finds libsocket.so.3 (car 2026-11-12: with PATH only, the loader
    // failed with "Could not load library libsocket.so.3")
    bool ok=spawn("/bin/sh",3,fdmap,&inh,argv,environ)>=0;
    close(nul);
    if(out>=0)close(out);
    return ok;
}

// HMI thread: waits for nbt_reset's exit code and shows the result on page 34
class SysPoll : public bmw::Runnable {
public:
    long started; bool active;
    SysPoll():started(0),active(false) {}
    void start() { started=mono_s(); if(!active&&g_sysApp){active=true;g_sysApp->post(this,500);} }
    void run() {
        active=false;
        if(!g_sysApp)return;
        int fd=open(kSysRc,O_RDONLY);
        if(fd<0){
            if(mono_s()-started<20){active=true;g_sysApp->post(this,500);return;}
            plog("system restart: no result from nbt_reset within 20 s",0);
            sysShow(kTxtSysNoAnswer);g_sysLastRun=-100000;
            return;
        }
        char buf[8]; ssize_t n=read(fd,buf,sizeof(buf)-1); close(fd);
        int rc=n>0&&buf[0]>='0'&&buf[0]<='9'?buf[0]-'0':-1;
        if(rc==0){plog("system restart: reset accepted",0);return;}     // the head unit restarts: "Rebooting ..." stays
        plog("system restart failed, nbt_reset exit",rc);
        sysShow(rc==2?kTxtSysRefused:rc==3?kTxtSysNoAnswer:kTxtSysNoGateway);
        g_sysLastRun=-100000;                                          // failed: a new attempt is allowed at once
    }
};
SysPoll g_sysPoll;

int g_sysHandlerObject=0;   // a null delegate object makes the HMI skip the handler (car 2026-11-12)
bool sysAskFocus(void*,const bmw::Parcel& p) {
    bool focused=false;p.readBool(focused);
    if(focused){g_sysAsk=mono_s();plog("system restart page focus",1);}
    return true;
}
bool sysGoFocus(void*,const bmw::Parcel& p) {
    bool focused=false;p.readBool(focused);
    if(!focused)return true;
    const long t=mono_s();
    if(t<kSysBootGuard){plog("system restart ignored: less than 30 s after boot",0);sysShow(kTxtSysTooEarly);return true;}
    if(t-g_sysAsk>kSysAskWindow){plog("system restart ignored: page 33 not opened just before",0);sysShow(kTxtSysOpenAgain);return true;}
    if(t-g_sysLastRun<kSysRepeatGuard){plog("system restart ignored: already started",0);sysShow(kTxtSysRunning);return true;}
    g_sysLastRun=t;
    plog("system restart requested, running nbt_reset",0);
    sysShow(kTxtSysRestarting);
    unlink(kSysRc);
    if(!sysRunReset()){plog("system restart: could not start nbt_reset",0);sysShow(kTxtSysNoGateway);g_sysLastRun=-100000;return true;}
    g_sysPoll.start();
    return true;
}

Entry entry;
bool created=false;
bmw::IPluginApp* create(bmw::IDispatcher& d,const char* name,const bmw::Bundle& p,const bmw::Bundle& c) {
    if(created)return 0;
    bmw::PluginApp* app=new bmw::PluginApp(d,bmw::BasicString<char>(name),p,c);
    entry.app=app;entry.stopping=false;entry.polling=false;entry.checker.e=&entry;entry.checker.pending=false;entry.verifier.e=&entry;entry.verifier.pending=false;
    entry.focusMask=entry.visibleMask=0;
    entry.back.app=app;entry.backAdvanced.app=app;
    entry.target.app=app;entry.target.e=&entry;entry.target.active=false;
    bmw::ActionDelegate onSettings={&entry,&Entry::settingsFocus};
    bmw::ActionDelegate onAdvanced={&entry,&Entry::advancedFocus};
    bmw::ActionDelegate onReset={&entry,&Entry::resetFocus};
    app->addHandler(kSettingsState,kFocus,onSettings);
    app->addHandler(kAdvancedState,kFocus,onAdvanced);
    app->addHandler(kResetState,kFocus,onReset);
    for(int i=0;i<kBoxCount;++i){
        bmw::ActionDelegate onBox={&entry.boxSlots[i],&Entry::boxAction};
        app->addHandler(kBoxes[i].action,onBox);
    }
    bmw::ActionDelegate onListen={&entry,&Entry::listenAction};
    bmw::ActionDelegate onYes={&entry,&Entry::resetYes};
    bmw::ActionDelegate onNo={&entry,&Entry::resetNo};
    app->addHandler(kListenAction,onListen);
    bmw::ActionDelegate onOpenApp={&entry,&Entry::openAppAction};
    app->addHandler(kOpenAppAction,onOpenApp);
    bmw::ActionDelegate onTui={&entry,&Entry::tuiAction};
    app->addHandler(kTuiAction,onTui);
    app->addHandler(kResetYes,onYes);
    app->addHandler(kResetNo,onNo);
    bmw::ActionDelegate onRebootNo={&entry,&Entry::rebootNo};
    app->addHandler(kRebootNo,onRebootNo);
    for(unsigned i=0;i<kHoldCount;++i){
        bmw::ActionDelegate onHold={&entry.slots[i],&Entry::holdFocus};
        bmw::ActionDelegate onHoldVisible={&entry.slots[i],&Entry::holdVisibility};
        app->addHandler(kHoldState+i,kFocus,onHold);
        app->addHandler(kHoldState+i,kVisible,onHoldVisible);  // type 11 = VISIBLE, as BMW's ActiveSeating registers it
    }
    g_sysApp=app;
    bmw::ActionDelegate onSysAsk={&g_sysHandlerObject,&sysAskFocus};
    bmw::ActionDelegate onSysGo={&g_sysHandlerObject,&sysGoFocus};
    app->addHandler(kSysAskState,kFocus,onSysAsk);
    app->addHandler(kSysGoState,kFocus,onSysGo);
    created=true;
    touch(kHidden);   // nothing is shown before the page is opened
    unlink(kShowRequest);                       // a request left from before this HMI start
    plog("app start at create",app->start()?1:0);
    entry.target.active=true;app->post(&entry.target,5000);   // show requests (Start at boot) before the page is opened
    g_cds.app=app;app->post(&g_cds,3000);
    {
        pthread_attr_t at; pthread_t th;
        pthread_attr_init(&at); pthread_attr_setdetachstate(&at,PTHREAD_CREATE_DETACHED);
        pthread_create(&th,&at,autostartThread,0);
        pthread_attr_destroy(&at);
    }
    return reinterpret_cast<bmw::IPluginApp*>(app);
}
void destroy(bmw::IPluginApp* p) {
    if(!created)return;
    entry.stopping=true;
    touch(kHidden);
    entry.checker.e=0;entry.verifier.e=0;entry.back.app=0;entry.backAdvanced.app=0;entry.target.app=0;g_sysApp=0;
    delete reinterpret_cast<bmw::PluginApp*>(p);   // native handler drops the queued runnable (entry is static)
    entry.app=0;
    created=false;
}
}
struct PluginAppInfo {
    uint16_t major,minor;const char* name;const char* vendor;
    bmw::IPluginApp*(*create)(bmw::IDispatcher&,const char*,const bmw::Bundle&,const bmw::Bundle&);
    void(*destroy)(bmw::IPluginApp*);
};
typedef char InfoSize[(sizeof(PluginAppInfo)==20)?1:-1];
extern "C" { PluginAppInfo pluginAppInfo={1,0,"NbtAndroidAuto","NBT-Project",create,destroy}; }
