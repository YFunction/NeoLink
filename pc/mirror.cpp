#include <windows.h>
#include <d3d11.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include "openvr.h"
using namespace vr;

static const int OW = 1728, OH = 960;   // shared-memory frame (2 x 864x960)
static const int EW = 864, EH = 960;    // per-eye output

int main(int argc, char **argv) {
    timeBeginPeriod(1);
    EVRInitError err;
    auto sys = VR_Init(&err, VRApplication_Background);
    if (!sys) { printf("VR init %d\n", err); return 1; }
    auto c = VRCompositor();
    if (!c) return 2;
    int index = -1;
    sys->GetDXGIOutputInfo(&index);
    IDXGIFactory1 *f = nullptr; IDXGIAdapter *a = nullptr;
    if (FAILED(CreateDXGIFactory1(IID_PPV_ARGS(&f))) || FAILED(f->EnumAdapters(index, &a))) return 3;
    ID3D11Device *dev = nullptr; ID3D11DeviceContext *ctx = nullptr;
    if (FAILED(D3D11CreateDevice(a, D3D_DRIVER_TYPE_UNKNOWN, nullptr, 0, nullptr, 0,
                                 D3D11_SDK_VERSION, &dev, nullptr, &ctx))) return 4;

    ID3D11ShaderResourceView *views[2] = {};
    ID3D11Resource *src[2] = {};
    D3D11_TEXTURE2D_DESC d{};
    for (int i = 0; i < 2; i++) {
        auto e = c->GetMirrorTextureD3D11(EVREye(i), dev, (void **)&views[i]);
        if (e || !views[i]) { printf("eye %d status %d\n", i, e); return 5; }
        views[i]->GetResource(&src[i]);
        D3D11_TEXTURE2D_DESC eye{};
        ((ID3D11Texture2D *)src[i])->GetDesc(&eye);
        if (i && (eye.Width != d.Width || eye.Height != d.Height || eye.Format != d.Format)) {
            fprintf(stderr,"Incompatible SteamVR eye surfaces\n");
            return 11;
        }
        d=eye;
        printf("eye %d mirror %ux%u format %u\n", i, d.Width, d.Height, d.Format);
        fflush(stdout);
    }
    const UINT MW = d.Width, MH = d.Height;
    bool rgba = d.Format >= 27 && d.Format <= 29;
    if (!rgba && d.Format != 87 && d.Format != 90 && d.Format != 91) return 9;

    // Two staging textures (double buffered) holding both eyes side by side.
    D3D11_TEXTURE2D_DESC sd{};
    sd.Width = MW * 2; sd.Height = MH; sd.MipLevels = 1; sd.ArraySize = 1;
    sd.Format = d.Format; sd.SampleDesc.Count = 1; sd.Usage = D3D11_USAGE_STAGING;
    sd.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    ID3D11Texture2D *stage[2] = {};
    for (auto &s : stage) if (FAILED(dev->CreateTexture2D(&sd, nullptr, &s))) return 6;

    auto handle = OpenFileMappingW(FILE_MAP_ALL_ACCESS, FALSE, L"Local\\NeoUSBv1");
    if (!handle) return 7;
    auto buf = (LONG *)MapViewOfFile(handle, FILE_MAP_ALL_ACCESS, 0, 0, 0);
    if (!buf) return 8;

    // Precomputed nearest-neighbour scaling tables (mirror texture -> 864x960).
    static int xs[EW], ys[EH];
    for (int x = 0; x < EW; x++) xs[x] = x * (int)MW / EW;
    for (int y = 0; y < EH; y++) ys[y] = y * (int)MH / EH;

    int frames = argc > 1 ? atoi(argv[1]) : 2160000;
    const char *dumpdir = argc > 2 ? argv[2] : nullptr;   // e.g. "out" to dump raw mirror
    int cur = 0, have = 0, n = 0;
    // The driver increments presents at IVRVirtualDisplay::Present. Do not
    // free-run against the compositor, which can expose a partially drawn eye.
    auto present = [buf]() { return InterlockedCompareExchange(buf+2,0,0); };
    LONG previous = present();
    bool valid[2] = {};
    LARGE_INTEGER freq, stat;
    QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&stat);
    // Recover if the last capture process exited during publication.
    if (buf[0]&1) InterlockedIncrement(buf);
    for (int k = 0; k < frames; k++) {
        if (k > 300 && GetTickCount() - DWORD(buf[8]) > 5000) break;   // compositor stopped
        LONG frame=present();
        const DWORD waitStart=GetTickCount();
        while(frame==previous) {
            if (GetTickCount() - waitStart > 5000) return 0;
            Sleep(1);
            frame=present();
        }
        previous=frame;
        ctx->CopySubresourceRegion(stage[cur], 0, 0, 0, 0, src[0], 0, nullptr);
        ctx->CopySubresourceRegion(stage[cur], 0, MW, 0, 0, src[1], 0, nullptr);
        ctx->Flush();
        valid[cur]=(present()==frame);
        if (have && valid[cur ^ 1]) {
            D3D11_MAPPED_SUBRESOURCE m;
            if (FAILED(ctx->Map(stage[cur ^ 1], 0, D3D11_MAP_READ, 0, &m))) return 10;
            // Debug dump: raw compositor mirror, before any scaling.
            static int dumped = 0;
            if (dumpdir && dumped < 3) {
                char path[512];
                snprintf(path, sizeof(path), "%s/mirror_%d.bin", dumpdir, dumped);
                FILE *f = fopen(path, "wb");
                if (f) {
                    for (UINT y = 0; y < MH; y++)
                        fwrite((const BYTE *)m.pData + (size_t)m.RowPitch * y, 4, MW * 2, f);
                    fclose(f);
                    printf("dumped %s  %ux%u pitch %u\n", path, MW * 2, MH, m.RowPitch);
                    fflush(stdout);
                }
                dumped++;
            }
            InterlockedIncrement(buf);                                 // odd: writing
            for (int y = 0; y < EH; y++) {
                const DWORD *r0 = (const DWORD *)((const BYTE *)m.pData + (size_t)m.RowPitch * ys[y]);
                const DWORD *r1 = r0 + MW;
                DWORD *dst = (DWORD *)buf + 16 + OW * y;
                if (rgba) {
                    for (int x = 0; x < EW; x++) {
                        DWORD v = r0[xs[x]];
                        dst[x] = (v & 0xff00ff00u) | ((v >> 16) & 255u) | ((v & 255u) << 16);
                        v = r1[xs[x]];
                        dst[EW + x] = (v & 0xff00ff00u) | ((v >> 16) & 255u) | ((v & 255u) << 16);
                    }
                } else {
                    for (int x = 0; x < EW; x++) { dst[x] = r0[xs[x]]; dst[EW + x] = r1[xs[x]]; }
                }
            }
            ctx->Unmap(stage[cur ^ 1], 0);
            InterlockedIncrement(buf);                                 // even: frame ready
            n++;
        }
        cur ^= 1;
        have = 1;

        LARGE_INTEGER now;
        if (n && n % 120 == 0) {
            QueryPerformanceCounter(&now);
            printf("mirror %d frames %.1f fps\n", n, 120.0 /
                   (double(now.QuadPart - stat.QuadPart) / freq.QuadPart));
            fflush(stdout);
            stat = now;
        }

    }
    printf("mirror done %d frames\n", n);
    for (auto v : views) c->ReleaseMirrorTextureD3D11(v);
    VR_Shutdown();
    timeEndPeriod(1);
    return 0;
}

