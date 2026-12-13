#include <windows.h>
#include <d3d11.h>
#include <cstdio>
#include <cstdlib>
#include "openvr.h"
using namespace vr;
int main(int argc,char**argv){
 EVRInitError err;auto sys=VR_Init(&err,VRApplication_Scene);
 if(!sys){printf("VR init %d\n",err);return 1;}
 auto c=VRCompositor();if(!c)return 2;
 int index=-1;sys->GetDXGIOutputInfo(&index);
 IDXGIFactory1* f=nullptr;IDXGIAdapter* a=nullptr;
 if(FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&f)))||FAILED(f->EnumAdapters(index,&a)))return 3;
 ID3D11Device* dev=nullptr;ID3D11DeviceContext* ctx=nullptr;
 if(FAILED(D3D11CreateDevice(a,D3D_DRIVER_TYPE_UNKNOWN,nullptr,0,nullptr,0,D3D11_SDK_VERSION,&dev,nullptr,&ctx)))return 4;

 D3D11_TEXTURE2D_DESC d={};d.MiscFlags=0;d.Width=864;d.Height=960;d.Format=DXGI_FORMAT_R8G8B8A8_UNORM;d.ArraySize=d.MipLevels=d.SampleDesc.Count=1;d.BindFlags=D3D11_BIND_RENDER_TARGET|D3D11_BIND_SHADER_RESOURCE;
 ID3D11Texture2D* tex[2]={};ID3D11RenderTargetView* rt[2]={};
 for(int i=0;i<2;i++){
  if(FAILED(dev->CreateTexture2D(&d,nullptr,&tex[i])))return 5;
  if(FAILED(dev->CreateRenderTargetView(tex[i],nullptr,&rt[i])))return 6;
 }
 // Known pattern: 8x8 checkerboard plus coloured border marks, so the mirror
 // can be measured for crop / stretch.
 static unsigned char px[864*960*4];
 for(int y=0;y<960;y++)for(int x=0;x<864;x++){
  int c=((x/108)+(y/120))&1;
  unsigned char* p=&px[(y*864+x)*4];
  p[0]=c?235:25; p[1]=c?235:25; p[2]=c?235:25; p[3]=255;
  if(y<24){p[0]=255;p[1]=0;p[2]=0;}            // top edge red
  if(y>=936){p[0]=0;p[1]=0;p[2]=255;}          // bottom edge blue
  if(x<24){p[0]=0;p[1]=255;p[2]=0;}            // left edge green
  if(x>=840){p[0]=255;p[1]=255;p[2]=0;}        // right edge yellow
 }
 for(int i=0;i<2;i++)ctx->UpdateSubresource(tex[i],0,nullptr,px,864*4,0);
 for(int j=0;j<180;j++){
  TrackedDevicePose_t poses[k_unMaxTrackedDeviceCount];c->WaitGetPoses(poses,k_unMaxTrackedDeviceCount,nullptr,0);
  for(int i=0;i<2;i++){
   ctx->UpdateSubresource(tex[i],0,nullptr,px,864*4,0);
   Texture_t t={tex[i],TextureType_DirectX,ColorSpace_Gamma};auto res=c->Submit(EVREye(i),&t);
   if(j==0||j==100)printf("submit %d %d\n",i,res);
  }
  ctx->Flush();c->PostPresentHandoff();
 }
 VR_Shutdown();return 0;
}


