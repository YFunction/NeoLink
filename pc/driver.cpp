#define NOMINMAX
#include <windows.h>
#include <d3d11.h>
#include <dxgi.h>
#include <cstring>
#include <cmath>
#include <chrono>
#include <thread>
#include "../out/driver_abi.h"
using namespace vr;
using Clock=std::chrono::steady_clock;
constexpr int W=1728,H=960;
constexpr int CTRL_STRIDE=128;
// Tunables that can be flipped without recompiling (useful for A/B tests).
static float EnvF(const char*n,float d){const char*v=getenv(n);return v?float(atof(v)):d;}

// Controller block, filled by stream.py from the "neo1usb.ctrl" socket.
struct CtrlState{
 volatile LONG seq,conn; float q[4]; float pos[3]; int keys[10]; int grip; DWORD tick; LONG pad[11];
};
struct Shared{
 volatile LONG seq,activated,presents,error;
 float q[4];
 DWORD tick; volatile DWORD eyeCm; DWORD pad[6];
 DWORD pixels[W*H];
 CtrlState ctrl[2];
};
static_assert(offsetof(Shared,eyeCm)==36);
static_assert(offsetof(Shared,pixels)==64);
static_assert(offsetof(Shared,ctrl)==64+W*H*4);
static_assert(sizeof(CtrlState)==CTRL_STRIDE);

static float QDot(const float*a,const float*b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]+a[3]*b[3];}
static void QSlerp(const float*a,const float*b,float t,float*out){
 float d=QDot(a,b);float bb[4]={b[0],b[1],b[2],b[3]};
 if(d<0){d=-d;for(auto&v:bb)v=-v;}
 if(d>0.9995f){for(int i=0;i<4;i++)out[i]=a[i]+(bb[i]-a[i])*t;float n=std::sqrt(QDot(out,out));if(n>0)for(int i=0;i<4;i++)out[i]/=n;return;}
 float th=acosf(d),s=sinf(th),wa=sinf((1-t)*th)/s,wb=sinf(t*th)/s;
 for(int i=0;i<4;i++)out[i]=a[i]*wa+bb[i]*wb;
}

struct Head: ITrackedDeviceServerDriver,IVRDisplayComponent,IVRVirtualDisplay {
 Shared* s=nullptr;
 uint32_t id=k_unTrackedDeviceIndexInvalid;
 ID3D11Device* dev=nullptr; ID3D11DeviceContext* ctx=nullptr;ID3D11Texture2D* copy=nullptr;
 Clock::time_point epoch=Clock::now(),next=epoch;
 EVRInitError Activate(uint32_t i)override{
  id=i;s->activated=1;
  auto p=VRProperties();auto k=p->TrackedDeviceToPropertyContainer(i);
  p->SetStringProperty(k,Prop_ModelNumber_String,"Neo1 USB");
  p->SetStringProperty(k,Prop_ManufacturerName_String,"Local");
  p->SetStringProperty(k,Prop_SerialNumber_String,"Neo1-USB");
  p->SetStringProperty(k,Prop_TrackingSystemName_String,"neo1usb");
  p->SetFloatProperty(k,Prop_DisplayFrequency_Float,60);
  p->SetFloatProperty(k,Prop_UserIpdMeters_Float,0.064f);
  p->SetFloatProperty(k,Prop_SecondsFromVsyncToPhotons_Float,0.035f);
  p->SetBoolProperty(k,Prop_HasDisplayComponent_Bool,true);
  p->SetBoolProperty(k,Prop_HasVirtualDisplayComponent_Bool,true);
  p->SetBoolProperty(k,Prop_ReportsTimeSinceVSync_Bool,true);
  p->SetUint64Property(k,Prop_CurrentUniverseId_Uint64,65421);
  return VRInitError_None;
 }
 void Deactivate()override{id=k_unTrackedDeviceIndexInvalid;if(s)s->activated=0;}
 void EnterStandby()override{}
 void DebugRequest(const char*,char* b,uint32_t n)override{if(n)b[0]=0;}
 void* GetComponent(const char* n)override{
  if(!_stricmp(n,IVRDisplayComponent_Version))return (IVRDisplayComponent*)this;
  if(!_stricmp(n,IVRVirtualDisplay_Version))return (IVRVirtualDisplay*)this;
  return nullptr;
 }
 DriverPose_t* GetPose(DriverPose_t* dst)override{*dst=GetPose();return dst;}
 DriverPose_t GetPose(){
  DriverPose_t p={};p.qDriverFromHeadRotation.w=p.qWorldFromDriverRotation.w=1;
  p.qRotation={s->q[0],s->q[1],s->q[2],s->q[3]};
  const DWORD cm=s->eyeCm;
  p.vecPosition[1]=(cm>=100 && cm<=220?cm:165)*.01;p.deviceIsConnected=true;p.poseIsValid=GetTickCount()-s->tick<1500;
  p.result=p.poseIsValid?TrackingResult_Running_OK:TrackingResult_Running_OutOfRange;return p;
 }
 void GetWindowBounds(int32_t*x,int32_t*y,uint32_t*w,uint32_t*h)override{*x=*y=0;*w=W;*h=H;}
 bool IsDisplayOnDesktop()override{return false;}
 bool IsDisplayRealDisplay()override{return false;}
 void GetRecommendedRenderTargetSize(uint32_t*w,uint32_t*h)override{
  static uint32_t ow=0,oh=0;
  if(!ow){float s=EnvF("NEO1_RENDER_SCALE",1.f);ow=uint32_t(W*0.5f*s);oh=uint32_t(H*s);}
  *w=ow;*h=oh;
 }
 void GetEyeOutputViewport(EVREye e,uint32_t*x,uint32_t*y,uint32_t*w,uint32_t*h)override{*x=e==Eye_Left?0:W/2;*y=0;*w=W/2;*h=H;}
 void GetProjectionRaw(EVREye,float*l,float*r,float*t,float*b)override{
  static float L=0,R=0,T=0,B=0;
  if(!L&&!R){L=EnvF("NEO1_PROJ_L",-1.f);R=EnvF("NEO1_PROJ_R",1.f);
             T=EnvF("NEO1_PROJ_T",-1.11f);B=EnvF("NEO1_PROJ_B",1.11f);}
  *l=L;*r=R;*t=T;*b=B;
 }
 // Two lens profiles. The empirical one is what the current 864x960/viewport pipeline
 // was tuned against. The official one comes from /vendor/etc/qvr/svrapi_config.txt
 // (K0=.684952714 K2=.126853243 K4=.14384007 K6=.108183761, centre-normalised,
 // r=1 at the viewport corner) and is only correct together with a wider render FOV /
 // overscan, so it stays behind NEO1_LENS_OFFICIAL=1 for experiments.
 static bool OfficialLens(){static int v=-1;if(v<0)v=getenv("NEO1_LENS_OFFICIAL")?1:0;return v!=0;}
 static bool IdentityLens(){static int v=-1;if(v<0)v=getenv("NEO1_LENS_IDENTITY")?1:0;return v!=0;}
 static float LensScale(float r2){
  if(IdentityLens())return 1.f;
  if(!OfficialLens())return .89f+.60f*r2;
  float rn2=r2*2.f; // viewport corner (r^2=.5) -> 1
  float s=.684952714f+.126853243f*rn2+.14384007f*rn2*rn2+.108183761f*rn2*rn2*rn2;
  return s/.684952714f;
 }
 DistortionCoordinates_t* ComputeDistortion(DistortionCoordinates_t* dst,EVREye,float u,float v)override{
  float x=u-.5f,y=v-.5f,k=LensScale(x*x+y*y);
  u=.5f+x*k;v=.5f+y*k;*dst={{u,v},{u,v},{u,v}};return dst;
 }
 bool ComputeInverseDistortion(HmdVector2_t*p,EVREye,uint32_t,float u,float v)override{
  if(!p)return false;
  float x=u-.5f,y=v-.5f,r=std::sqrt(x*x+y*y);
  if(r<1e-6f){p->v[0]=u;p->v[1]=v;return true;}
  float lo=0,hi=1.5f;
  for(int i=0;i<24;i++){float m=(lo+hi)*.5f;if(m*LensScale(m*m)<r)lo=m;else hi=m;}
  float s=(lo+hi)*.5f/r;
  p->v[0]=.5f+x*s;p->v[1]=.5f+y*s;return true;
 }
 void Present(const PresentInfo_t* in,uint32_t)override{if(s && in)InterlockedIncrement(&s->presents);}
 void WaitForPresent()override{
  next+=std::chrono::microseconds(16667);auto now=Clock::now();
  if(next<now)next=now;else std::this_thread::sleep_until(next);
 }
 bool GetTimeSinceLastVsync(float*t,uint64_t*n)override{
  double a=std::chrono::duration<double>(Clock::now()-epoch).count()*60;*n=(uint64_t)a;*t=float((a-*n)/60);return true;
 }
};

// Single Pico controller exposed as a Vive wand (input profile from the htc driver).
struct Ctrl: ITrackedDeviceServerDriver {
 Shared* s=nullptr;
 uint32_t id=k_unTrackedDeviceIndexInvalid;
 int hand=0;
 float prevQ[4]={1,0,0,0},prevP[3]={0,0,0};bool hasQ=false,hasP=false;
 VRInputComponentHandle_t trigClick=0,trigVal=0,padX=0,padY=0,padClick=0,padTouch=0,gripClick=0,menuClick=0,haptic=0;
 EVRInitError Activate(uint32_t i)override{
  id=i;
  auto p=VRProperties();auto c=p->TrackedDeviceToPropertyContainer(i);
  p->SetStringProperty(c,Prop_ModelNumber_String,hand?"Neo1 Controller R":"Neo1 Controller L");
  p->SetStringProperty(c,Prop_ManufacturerName_String,"Pico");
  p->SetStringProperty(c,Prop_SerialNumber_String,hand?"Neo1-Ctrl-R":"Neo1-Ctrl-L");
  p->SetStringProperty(c,Prop_TrackingSystemName_String,"neo1usb");
  p->SetStringProperty(c,Prop_ControllerType_String,"vive_controller");
  p->SetStringProperty(c,Prop_InputProfilePath_String,"{htc}/input/vive_controller_profile.json");
  p->SetStringProperty(c,Prop_RenderModelName_String,"vr_controller_vive_1_5");
  p->SetInt32Property(c,Prop_ControllerRoleHint_Int32,hand?TrackedControllerRole_RightHand:TrackedControllerRole_LeftHand);
  p->SetBoolProperty(c,Prop_DeviceIsWireless_Bool,true);
  p->SetBoolProperty(c,Prop_DeviceProvidesBatteryStatus_Bool,false);
  auto in=VRDriverInput();
  in->CreateBooleanComponent(c,"/input/trigger/click",&trigClick);
  in->CreateScalarComponent(c,"/input/trigger/value",&trigVal,VRScalarType_Absolute,VRScalarUnits_NormalizedOneSided);
  in->CreateScalarComponent(c,"/input/trackpad/x",&padX,VRScalarType_Absolute,VRScalarUnits_NormalizedTwoSided);
  in->CreateScalarComponent(c,"/input/trackpad/y",&padY,VRScalarType_Absolute,VRScalarUnits_NormalizedTwoSided);
  in->CreateBooleanComponent(c,"/input/trackpad/click",&padClick);
  in->CreateBooleanComponent(c,"/input/trackpad/touch",&padTouch);
  in->CreateBooleanComponent(c,"/input/grip/click",&gripClick);
  in->CreateBooleanComponent(c,"/input/application_menu/click",&menuClick);
  in->CreateHapticComponent(c,"/output/haptic",&haptic);
  return VRInitError_None;
 }
 void Deactivate()override{id=k_unTrackedDeviceIndexInvalid;}
 void EnterStandby()override{}
 void DebugRequest(const char*,char* b,uint32_t n)override{if(n)b[0]=0;}
 void* GetComponent(const char*)override{return nullptr;}
 DriverPose_t* GetPose(DriverPose_t* dst)override{*dst=Pose();return dst;}
 DriverPose_t Pose(){
  auto& c=s->ctrl[hand];
  float q[4]={1,0,0,0},p[3]={0,0,0};int conn=0;DWORD tick=0;
  for(int tries=0;tries<4;tries++){
   LONG a=c.seq;if(a&1)continue;
   q[0]=c.q[0];q[1]=c.q[1];q[2]=c.q[2];q[3]=c.q[3];
   p[0]=c.pos[0];p[1]=c.pos[1];p[2]=c.pos[2];
   conn=c.conn;tick=c.tick;
   if(a==c.seq)break;
  }
  float n=std::sqrt(q[0]*q[0]+q[1]*q[1]+q[2]*q[2]+q[3]*q[3]);
  if(n>0.1f){for(auto&v:q)v/=n;}else{q[0]=1;q[1]=q[2]=q[3]=0;}
  const float* qo=q;
  if(!hasQ){memcpy(prevQ,qo,sizeof(qo));hasQ=true;}
  else QSlerp(prevQ,qo,0.4f,prevQ);
  if(!hasP){memcpy(prevP,p,sizeof(p));hasP=true;}
  else for(int i=0;i<3;i++)prevP[i]+=(p[i]-prevP[i])*0.4f;
  DriverPose_t r={};r.qDriverFromHeadRotation.w=r.qWorldFromDriverRotation.w=1;
  r.qRotation={prevQ[0],prevQ[1],prevQ[2],prevQ[3]};
  r.vecPosition[0]=prevP[0];r.vecPosition[1]=prevP[1];r.vecPosition[2]=prevP[2];
  r.deviceIsConnected=(conn==1);
  r.poseIsValid=r.deviceIsConnected&&GetTickCount()-tick<1500;
  r.result=r.poseIsValid?TrackingResult_Running_OK:TrackingResult_Running_OutOfRange;
  return r;
 }
 void Update(){
  auto& c=s->ctrl[hand];
  bool trig=(c.keys[7]>170)||(c.keys[2]!=0);
  float tv=c.keys[7]/255.f;if(tv<0)tv=0;if(tv>1)tv=1;
  float sx=(c.keys[0]-128)/128.f,sy=(128-c.keys[1])/128.f;
  bool padc=c.keys[4]!=0;
  bool padT=padc||abs(c.keys[0]-128)>6||abs(c.keys[1]-128)>6;
  bool grip=(c.keys[8]>170)||(c.keys[3]!=0)||(c.grip>170);
  bool menu=c.keys[5]!=0;
  auto in=VRDriverInput();
  in->UpdateBooleanComponent(trigClick,trig,0);
  in->UpdateScalarComponent(trigVal,tv,0);
  in->UpdateScalarComponent(padX,sx,0);
  in->UpdateScalarComponent(padY,sy,0);
  in->UpdateBooleanComponent(padClick,padc,0);
  in->UpdateBooleanComponent(padTouch,padT,0);
  in->UpdateBooleanComponent(gripClick,grip,0);
  in->UpdateBooleanComponent(menuClick,menu,0);
 }
};

struct Provider: IServerTrackedDeviceProvider {
 Head h;Ctrl ctrl[2];HANDLE map=nullptr;
 EVRInitError Init(IVRDriverContext*c)override{
  VR_INIT_SERVER_DRIVER_CONTEXT(c);
  map=OpenFileMappingW(FILE_MAP_ALL_ACCESS,FALSE,L"Local\\NeoUSBv1");
  if(!map)return VRInitError_Init_HmdNotFound;
  h.s=(Shared*)MapViewOfFile(map,FILE_MAP_ALL_ACCESS,0,0,sizeof(Shared));
  if(!h.s)return VRInitError_Driver_Failed;
  for(int i=0;i<2;i++){ctrl[i].s=h.s;ctrl[i].hand=i;}
  VRServerDriverHost()->TrackedDeviceAdded("Neo1-USB",TrackedDeviceClass_HMD,&h);
  VRServerDriverHost()->TrackedDeviceAdded("Neo1-Ctrl-L",TrackedDeviceClass_Controller,&ctrl[0]);
  VRServerDriverHost()->TrackedDeviceAdded("Neo1-Ctrl-R",TrackedDeviceClass_Controller,&ctrl[1]);
  return VRInitError_None;
 }
 void Cleanup()override{if(h.s)UnmapViewOfFile(h.s);h.s=nullptr;if(map)CloseHandle(map);map=nullptr;VR_CLEANUP_SERVER_DRIVER_CONTEXT();}
 const char*const*GetInterfaceVersions()override{return k_InterfaceVersions;}
 void RunFrame()override{
  if(!h.s)return;
  if(h.id!=k_unTrackedDeviceIndexInvalid)VRServerDriverHost()->TrackedDevicePoseUpdated(h.id,h.GetPose(),sizeof(DriverPose_t));
  for(auto&c:ctrl)if(c.id!=k_unTrackedDeviceIndexInvalid){
   VRServerDriverHost()->TrackedDevicePoseUpdated(c.id,c.Pose(),sizeof(DriverPose_t));
   c.Update();
  }
 }
 bool ShouldBlockStandbyMode()override{return false;}
 void EnterStandby()override{} void LeaveStandby()override{}
} provider;
extern "C" __declspec(dllexport) void* HmdDriverFactory(const char* name,int* code){
 if(!strcmp(name,IServerTrackedDeviceProvider_Version))return &provider;
 if(code)*code=VRInitError_Init_InterfaceNotFound;return nullptr;
}
