package local.neo1.usb;

import android.app.Activity;
import android.os.*;
import android.view.*;
import android.graphics.*;
import android.widget.FrameLayout;
import android.util.Log;
import android.media.*;
import android.hardware.*;
import android.net.*;
import java.io.*;
import javax.net.ssl.*;
import java.security.*;
import android.security.keystore.*;
import java.net.InetSocketAddress;
import java.net.NetworkInterface;
import java.util.Collections;
import java.nio.*;
import java.util.concurrent.atomic.AtomicInteger;
import com.picovr.picovrlib.cvcontrollerclient.BindControllerCallback;
import com.picovr.picovrlib.cvcontrollerclient.ControllerClient;

public class Main extends Activity implements SensorEventListener, SurfaceHolder.Callback {
    static final String TAG="Neo1USB";
    boolean wifi;
    volatile boolean chat;
    volatile String address="";
    SensorManager sensors;
    SurfaceView view;
    volatile float[] orientation={1,0,0,0};
    volatile int sensorType=0;
    volatile long lastNs;
    volatile Session session;
    boolean active;
    Thread ctrlThread;
    volatile LocalServerSocket ctrlServer;
    volatile LocalSocket ctrlSocket;
    volatile DataOutputStream ctrlOut;
    final AtomicInteger rendered=new AtomicInteger();

    // Android may also deliver the Pico Back key to the foreground Activity.
    // Keep Home untouched. Forward Back/Menu as a single Vive menu press.
    volatile boolean menuHeld;
    volatile long menuUntil;
    @Override public boolean dispatchKeyEvent(KeyEvent event){
        int code=event.getKeyCode();
        if(chat && (code==KeyEvent.KEYCODE_BACK || code==KeyEvent.KEYCODE_MENU)){
            if(event.getAction()==KeyEvent.ACTION_DOWN){
                menuHeld=true;
                menuUntil=SystemClock.uptimeMillis()+110;
            }else if(event.getAction()==KeyEvent.ACTION_UP)menuHeld=false;
            return true;
        }
        return super.dispatchKeyEvent(event);
    }
    Waiting waiting;
    volatile long lastFrame;
    volatile String phase="等待电脑连接";
    // Keep each eye's text centred, rotated like the encoded video.
    class Waiting extends View {
        final Paint pen=new Paint(Paint.ANTI_ALIAS_FLAG);
        Waiting(){super(Main.this);}
        void line(Canvas c,String text,int y,int size,int color,boolean bold){
            pen.setTextSize(size);pen.setColor(color);pen.setFakeBoldText(bold);
            c.drawText(text,0,y,pen);
        }
        protected void onDraw(Canvas c){
            c.drawColor(0xff0c192c);
            pen.setTextAlign(Paint.Align.CENTER);
            for(int i=0;i<2;i++){
                c.save();
                c.translate(getWidth()*(.25f+.5f*i),getHeight()*.5f);
                float scale=Math.min(getWidth()/2880f,getHeight()/1600f);
                c.scale(-scale,-scale);
                line(c,"N E O    L I N K",-185,34,0xff67e8cb,true);
                line(c,phase,-65,62,0xfff2f7ff,true);
                line(c,wifi?"Wi-Fi    "+address:"用 USB 数据线连接头显和电脑",35,36,0xffc1d3ea,false);
                line(c,wifi?"电脑勾选无线串流，点击开始串流":"在电脑上打开 Neo Link，点击开始串流",96,34,0xffc1d3ea,false);
                line(c,"进入串流后，长按扳机 2 秒校准",210,30,0xff80a8cb,false);
                c.restore();
            }
        }
    }
    final Runnable refresh=new Runnable(){
        public void run(){
            if(!active)return;
            boolean playing=lastFrame!=0 && SystemClock.uptimeMillis()-lastFrame<3000;
            waiting.setVisibility(playing?View.GONE:View.VISIBLE);
            if(!playing)waiting.invalidate();
            waiting.postDelayed(this,450);
        }
    };
    public void onCreate(Bundle b){
        super.onCreate(b);
        wifi=getIntent().getBooleanExtra("wifi",getPreferences(0).contains("token"));
        chat=getIntent().getBooleanExtra("vrchat",false);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        sensors=(SensorManager)getSystemService(SENSOR_SERVICE);
        view=new SurfaceView(this);
        view.getHolder().addCallback(this);
        FrameLayout root=new FrameLayout(this);
        root.addView(view);
        waiting=new Waiting();
        root.addView(waiting);
        setContentView(root);
        for(Sensor s:sensors.getSensorList(Sensor.TYPE_ALL))Log.i(TAG,"sensor "+s.getType()+" "+s.getName());
    }
    void immersive(){getWindow().getDecorView().setSystemUiVisibility(5894);}
    public void onWindowFocusChanged(boolean focus){super.onWindowFocusChanged(focus);if(focus)immersive();}
    protected void onResume(){
        super.onResume(); active=true; immersive(); lastNs=0;
        for(int t:new int[]{15,11,4}){
            Sensor s=sensors.getDefaultSensor(t);
            if(s!=null && sensors.registerListener(this,s,5000)){sensorType=t;break;}
        }
        Log.i(TAG,"tracking="+sensorType+" rotation="+getWindowManager().getDefaultDisplay().getRotation());
        lastFrame=0;phase="等待电脑连接";refresh.run();
        startControllers();
        startIfReady();
    }
    protected void onPause(){
        waiting.removeCallbacks(refresh);active=false;menuHeld=false;menuUntil=0;stopControllers();stopSession();sensors.unregisterListener(this);sensorType=0;super.onPause();
    }
    public void surfaceCreated(SurfaceHolder h){startIfReady();}
    public void surfaceChanged(SurfaceHolder h,int fmt,int w,int ht){Log.i(TAG,"surface "+w+"x"+ht);}
    public void surfaceDestroyed(SurfaceHolder h){stopSession();}
    void stopSession(){Session old=session;session=null;if(old!=null)old.finishSession();}
    void startIfReady(){
        Surface s=view.getHolder().getSurface();
        if(!active||!s.isValid()||session!=null)return;
        session=new Session(s);session.start();
    }
    public void onAccuracyChanged(Sensor s,int acc){}
    static String fmt(float[] a){
        if(a==null)return "null";
        StringBuilder b=new StringBuilder("[");
        for(int i=0;i<a.length;i++){if(i>0)b.append(',');b.append(Math.round(a[i]*1000)/1000f);}
        return b.append(']').toString();
    }
    static String fmt(int[] a){return a==null?"null":java.util.Arrays.toString(a);}
    void startControllers(){
        if(ctrlThread!=null)return;
        try{
            ControllerClient.registerBindCallback(new BindControllerCallback(){
                public void bindSuccess(){
                    Log.i(TAG,"CTRL bound main="+ControllerClient.getMainControllerIndex()
                        +" type="+ControllerClient.getControllerType()
                        +" trigger="+ControllerClient.isEnbleTrigger());
                }
                public void unbindSuccess(){Log.i(TAG,"CTRL unbound");}
                public void controllerConnectStateChanged(int i,int s){Log.i(TAG,"CTRL "+i+" connect="+s);}
            });
            ControllerClient.bindControllerService(this);
        }catch(Throwable t){Log.e(TAG,"CTRL bind failed",t);}
        ctrlThread=new Thread(()->{
            float[] q0=new float[7],q1=new float[7];
            int[] k0=new int[10],k1=new int[10];
            int c0=0,c1=0,g0=0,g1=0,beat=0;
            q0[3]=1;q1[3]=1;
            while(active){
                java.util.Arrays.fill(k0,0);java.util.Arrays.fill(k1,0);
                try{
                    c0=ControllerClient.getControllerConnectionState(0);
                    c1=ControllerClient.getControllerConnectionState(1);
                    if(c0==1){
                        float[] s=ControllerClient.getControllerSensorState(0);
                        if(s!=null)for(int j=0;j<7&&j<s.length;j++)q0[j]=s[j];
                        int[] k=ControllerClient.getControllerKeyEvent(0);
                        if(k!=null&&k.length>0)for(int j=0;j<10&&j<k.length;j++)k0[j]=k[j];
                        g0=ControllerClient.getControllerGripValue(0);
                    }
                    if(c1==1){
                        float[] s=ControllerClient.getControllerSensorState(1);
                        if(s!=null)for(int j=0;j<7&&j<s.length;j++)q1[j]=s[j];
                        int[] k=ControllerClient.getControllerKeyEvent(1);
                        if(k!=null&&k.length>0)for(int j=0;j<10&&j<k.length;j++)k1[j]=k[j];
                        g1=ControllerClient.getControllerGripValue(1);
                    }
                }catch(Throwable ignored){}
                DataOutputStream out=ctrlOut;
                if(out!=null){
                    try{
                        out.writeInt(0x4e43544c);
                        boolean menu=menuHeld || SystemClock.uptimeMillis()<menuUntil;
                        boolean sdkMenu=(c0==1 && k0[2]!=0)||(c1==1 && k1[2]!=0);
                        if(menu && !sdkMenu){
                            if(c0==1){ k0[5]=1; }
                            else if(c1==1){ k1[5]=1; }
                        }
                        writeCtrl(out,c0,q0,k0,g0);
                        writeCtrl(out,c1,q1,k1,g1);
                        out.flush();
                    }catch(Exception e){if(active&&!wifi)Log.w(TAG,"ctrl send",e);if(out==ctrlOut)ctrlOut=null;}
                }
                if(++beat>=40){
                    beat=0;
                    Log.i(TAG,"CTRL c0 conn="+c0+" q="+fmt(q0)+" k="+fmt(k0)+" c1 conn="+c1+" q="+fmt(q1)+" k="+fmt(k1)+" g="+g1);
                }
                try{Thread.sleep(25);}catch(Exception e){break;}
            }
        });
        ctrlThread.setDaemon(true);ctrlThread.start();
        if(wifi)return;
        Thread srv=new Thread(()->{
            try{
                for(int i=0;i<30 && active && ctrlServer==null;i++){
                    try{ctrlServer=new LocalServerSocket("neo1usb.ctrl");}
                    catch(IOException e){try{Thread.sleep(100);}catch(Exception ignored){}}
                }
                if(ctrlServer==null)return;
                Log.i(TAG,"CTRL socket ready");
                while(active){
                    LocalSocket c=ctrlServer.accept();
                    ctrlSocket=c;
                    ctrlOut=new DataOutputStream(new BufferedOutputStream(c.getOutputStream(),512));
                    try{while(active&&c.getInputStream().read()>=0){}}
                    catch(Exception ignored){}
                    finally{ctrlOut=null;ctrlSocket=null;try{c.close();}catch(Exception ignored){}}
                }
            }catch(Exception e){if(active)Log.e(TAG,"ctrl server",e);}
        });
        srv.setDaemon(true);srv.start();
    }
    void writeCtrl(DataOutputStream out,int conn,float[] q,int[] k,int grip)throws Exception{
        out.writeInt(conn);
        for(int j=0;j<4;j++)out.writeFloat(q[j]);
        for(int j=4;j<7;j++)out.writeFloat(q[j]*0.001f);
        for(int j=0;j<10;j++)out.writeInt(k[j]);
        out.writeInt(grip);
    }
    void stopControllers(){
        try{ControllerClient.unbindControllerService(this);}catch(Throwable ignored){}
        Thread t=ctrlThread;ctrlThread=null;if(t!=null)t.interrupt();
        ctrlOut=null;
        LocalSocket c=ctrlSocket;ctrlSocket=null;if(c!=null){try{c.close();}catch(Exception ignored){}}
        LocalServerSocket s=ctrlServer;ctrlServer=null;
        if(s!=null)new Thread(()->{
            try(LocalSocket w=new LocalSocket()){w.connect(new LocalSocketAddress("neo1usb.ctrl"));}catch(Exception ignored){}
            try{s.close();}catch(Exception ignored){}
        }).start();
    }
    public void onSensorChanged(SensorEvent e){
        float[] q=new float[4];
        if(e.sensor.getType()==4){
            float dt=(float)((e.timestamp-lastNs)*0.5e-9);
            if(lastNs!=0 && dt>0 && dt<0.05){
                float x=e.values[0]*dt,y=e.values[1]*dt,z=e.values[2]*dt;
                float[] a=orientation;
                q[0]=a[0]-a[1]*x-a[2]*y-a[3]*z;
                q[1]=a[1]+a[0]*x+a[2]*z-a[3]*y;
                q[2]=a[2]+a[0]*y+a[3]*x-a[1]*z;
                q[3]=a[3]+a[0]*z+a[1]*y-a[2]*x;
                float len=(float)Math.sqrt(q[0]*q[0]+q[1]*q[1]+q[2]*q[2]+q[3]*q[3]);
                for(int j=0;j<4;j++)q[j]/=len;
            }else q=orientation;
        }else SensorManager.getQuaternionFromVector(q,e.values);
        orientation=q; lastNs=e.timestamp;
    }
    class Session extends Thread{
        final Surface surface;
        final boolean demo=getIntent().getBooleanExtra("demo",false);
        volatile boolean live=true;
        volatile LocalServerSocket server;
        volatile LocalSocket socket;
        volatile SSLServerSocket listener;
        volatile SSLSocket video,poseLink,pad,pending;
        volatile Discovery discovery;
        void discover(android.net.wifi.WifiManager wm){
            android.net.wifi.WifiManager.MulticastLock lock=wm.createMulticastLock("NeoLink discovery");
            try{
                try{lock.acquire();}catch(SecurityException ignored){}
                while(live){
                    try(Discovery service=new Discovery(token,48472)){
                        discovery=service;
                        if(live)service.serve();
                    }catch(Exception ex){
                        if(live){Log.w(TAG,"Discovery unavailable",ex);SystemClock.sleep(2500);}
                    }
                }
            }finally{if(lock.isHeld())lock.release();}
        }
        volatile LocalServerSocket pairing;
        byte[] token;
        void closeQuiet(Closeable c){if(c!=null)try{c.close();}catch(IOException ignored){}}
        void closeLinks(){
            ctrlOut=null;
            closeQuiet(video);closeQuiet(poseLink);closeQuiet(pad);closeQuiet(pending);
        }
        // Only the USB debugging daemon may fetch the pin and the per-install secret.
        void pair(byte[] pin){
            try(LocalServerSocket local=new LocalServerSocket("neo1usb.pair")){
                pairing=local;
                while(live){
                    try(LocalSocket c=local.accept()){
                        int uid=c.getPeerCredentials().getUid();
                        if(uid!=2000 && uid!=0)continue;
                        OutputStream out=c.getOutputStream();
                        out.write(pin);out.write(token);out.flush();return;
                    }
                }
            }catch(Exception e){if(live)Log.w(TAG,"pair",e);}
        }
        SSLSocket acceptLink(int role)throws Exception{
            SSLSocket c=(SSLSocket)listener.accept();
            pending=c;
            c.setTcpNoDelay(true);c.setSoTimeout(3500);
            DataInputStream in=new DataInputStream(c.getInputStream());
            byte[] key=new byte[32];in.readFully(key);
            if(!MessageDigest.isEqual(key,token))throw new IOException("authentication failed");
            int kind=in.read();
            if(role==1 && kind==0){
                DataOutputStream reply=new DataOutputStream(c.getOutputStream());
                android.content.pm.PackageInfo info=getPackageManager().getPackageInfo(getPackageName(),0);
                reply.writeByte(0);
                reply.writeInt(info.versionCode);
                reply.writeUTF(info.versionName);
                reply.flush();
                c.close();
                return null;
            }
            if(kind!=role)throw new IOException("invalid channel");
            if(role==1)chat=in.readUnsignedByte()==1;
            c.getOutputStream().write(role);
            c.setSoTimeout(6000);
            return c;
        }
        void wireless()throws Exception{
            KeyStore ks=KeyStore.getInstance("AndroidKeyStore");ks.load(null);
            String alias="NeoLink";
            if(!ks.containsAlias(alias)){
                KeyPairGenerator g=KeyPairGenerator.getInstance("RSA","AndroidKeyStore");
                g.initialize(new KeyGenParameterSpec.Builder(alias,KeyProperties.PURPOSE_SIGN)
                    .setKeySize(2048).setDigests("NONE","SHA-256","SHA-384","SHA-512")
                    .setSignaturePaddings("PKCS1").build());
                g.generateKeyPair();
            }
            KeyManagerFactory km=KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
            km.init(ks,null);
            SSLContext ctx=SSLContext.getInstance("TLSv1.2");
            ctx.init(km.getKeyManagers(),null,null);
            String saved=getPreferences(0).getString("token",null);
            if(saved==null){
                token=new byte[32];new SecureRandom().nextBytes(token);
                getPreferences(0).edit().putString("token",android.util.Base64.encodeToString(token,2)).commit();
            }else token=android.util.Base64.decode(saved,2);
            listener=(SSLServerSocket)ctx.getServerSocketFactory().createServerSocket();
            listener.setEnabledProtocols(new String[]{"TLSv1.2"});
            listener.setEnabledCipherSuites(new String[]{"TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256"});
            listener.setReuseAddress(true);listener.bind(new InetSocketAddress(48471),5);
            if(!live)return;
            byte[] pin=MessageDigest.getInstance("SHA-256").digest(ks.getCertificate(alias).getEncoded());
            if(getIntent().getBooleanExtra("pair",false))new Thread(()->pair(pin)).start();
            android.net.wifi.WifiManager wm=(android.net.wifi.WifiManager)getApplicationContext().getSystemService(WIFI_SERVICE);
            android.net.wifi.WifiManager.WifiLock lock=wm.createWifiLock(android.net.wifi.WifiManager.WIFI_MODE_FULL_HIGH_PERF,"NeoLink");
            new Thread(()->discover(wm),"NeoDiscovery").start();
            Log.i(TAG,"Wi-Fi ready");
            long verifiedUntil=0;
            while(live){
                boolean streamStarted=false;
                try{
                    NetworkInterface net=NetworkInterface.getByName("wlan0");
                    address="请连接无线网络";
                    if(net!=null)for(java.net.InetAddress ip:Collections.list(net.getInetAddresses()))
                        if(ip instanceof java.net.Inet4Address)address=ip.getHostAddress();
                    listener.setSoTimeout(2000);
                    video=acceptLink(1);
                    if(video==null){verifiedUntil=SystemClock.uptimeMillis()+60000;continue;}
                    lock.acquire();
                    listener.setSoTimeout(5000);
                    poseLink=acceptLink(2);pad=acceptLink(3);
                    ctrlOut=new DataOutputStream(new BufferedOutputStream(pad.getOutputStream(),512));
                    streamStarted=true;
                    phase="正在接收无线画面";
                    receive(video.getInputStream(),poseLink.getOutputStream());
                }catch(java.net.SocketTimeoutException|EOFException ignored){}
                catch(Exception e){if(live)Log.w(TAG,"Wi-Fi session",e);}
                finally{
                    if(lock.isHeld())lock.release();
                    if(streamStarted)verifiedUntil=SystemClock.uptimeMillis()+60000;
                    closeLinks();lastFrame=0;
                    phase=SystemClock.uptimeMillis()<verifiedUntil?"无线已验证，等待串流":"等待无线连接";
                }
            }
        }
        Session(Surface s){surface=s;}
        void finishSession(){
            live=false;
            if(wifi){closeQuiet(discovery);closeQuiet(listener);closeQuiet(pairing);closeLinks();}
            try{if(socket!=null)socket.close();}catch(Exception ignored){}
            if(server!=null)new Thread(()->{
                try(LocalSocket wake=new LocalSocket()){
                    wake.connect(new LocalSocketAddress("neo1usb.v1"));
                }catch(Exception ignored){}
                try{server.close();}catch(Exception ignored){}
            }).start();
            interrupt();
        }
        public void run(){
            try{
                if(wifi&&!demo){wireless();return;}
                if(demo){while(live){try{receive(null,null);}catch(EOFException end){Log.i(TAG,"demo rendered="+rendered.get());}}return;}
                for(int i=0;live && server==null;i++){
                    try{server=new LocalServerSocket("neo1usb.v1");}
                    catch(IOException err){if(i>=20)throw err;Thread.sleep(100);}
                }
                Log.i(TAG,"ready for USB");
                while(live){
                    socket=server.accept();
                    if(!live){socket.close();break;}
                    phase="正在接收画面";
                    try{receive(socket.getInputStream(),socket.getOutputStream());}catch(Exception ex){if(live)Log.w(TAG,"session ended",ex);}
                    finally{phase="连接中断，等待重连";lastFrame=0;socket.close();}
                }
            }catch(Exception ex){if(live)Log.e(TAG,"USB",ex);}
            finally{finishSession();}
        }
        void receive(InputStream input,OutputStream output)throws Exception{
            DataInputStream in=new DataInputStream(new BufferedInputStream(demo?getAssets().open("sample.bin"):input,131072));
            if(in.readInt()!=0x4e454f31)return;
            int width=in.readInt(),height=in.readInt();
            if(width<32||height<32||width>2880||height>1600)return;
            final DataOutputStream out=demo?null:new DataOutputStream(output);
            rendered.set(0);
            final MediaCodec decoder=MediaCodec.createDecoderByType("video/avc");
            Thread tx=new Thread(()->{
                ByteBuffer buf=ByteBuffer.allocate(32);
                try{
                    while(live && !Thread.currentThread().isInterrupted()){
                        buf.clear();buf.putInt(0x504f5345);buf.putInt(lastNs==0?0:sensorType);
                        buf.putInt(rendered.get());buf.putInt(getWindowManager().getDefaultDisplay().getRotation());
                        for(float v:orientation) buf.putFloat(v);
                        out.write(buf.array());
                        Thread.sleep(8);
                    }
                }catch(Exception ignored){}
            });
            try{
                Log.i(TAG,"decoder "+decoder.getName()+" "+width+"x"+height);
                MediaFormat fmt=MediaFormat.createVideoFormat("video/avc",width,height);
                fmt.setInteger(MediaFormat.KEY_MAX_INPUT_SIZE,1024*1024);
                decoder.configure(fmt,surface,null,0);
                decoder.setOnFrameRenderedListener((c,pts,ns)->{
                    if(!live || session!=this)return;
                    lastFrame=SystemClock.uptimeMillis();
                    if(rendered.get()==0)waiting.setVisibility(View.GONE);
                    phase="画面暂停，等待恢复";
                    int n=rendered.incrementAndGet();
                    if(n==1||n%300==0)Log.i(TAG,"displayed="+n+" sensor="+sensorType);
                },new Handler(Looper.getMainLooper()));
                decoder.start();if(!demo)tx.start();
                decoder.setVideoScalingMode(MediaCodec.VIDEO_SCALING_MODE_SCALE_TO_FIT);
                MediaCodec.BufferInfo info=new MediaCodec.BufferInfo();
                byte[] bytes=new byte[1048576];
                long pts=0;
                while(live){
                    int len=in.readInt();
                    if(len<1||len>bytes.length)break;
                    in.readFully(bytes,0,len);
                    if(pts==0)Log.i(TAG,"first packet "+len);
                    if(demo)Thread.sleep(17);
                    int idx;
                    do{
                        int o;
                        while((o=decoder.dequeueOutputBuffer(info,0))!=-1){
                            if(o>=0)decoder.releaseOutputBuffer(o,true);
                            else if(o==-2)Log.i(TAG,"output "+decoder.getOutputFormat());
                        }
                        idx=decoder.dequeueInputBuffer(3000);
                    }while(idx<0 && live);
                    if(!live)break;
                    ByteBuffer b=decoder.getInputBuffer(idx);b.clear();b.put(bytes,0,len);
                    decoder.queueInputBuffer(idx,0,len,pts,0);pts+=16667;
                }
            }finally{tx.interrupt();decoder.release();in.close();}
        }
    }
}

