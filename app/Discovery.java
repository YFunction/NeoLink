package local.neo1.usb;

import java.io.Closeable;
import java.io.IOException;
import java.net.*;
import java.security.*;
import java.util.Arrays;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

// Only authenticated requests get a reply. No IP, key or persistent ID in packets.
final class Discovery implements Closeable {
    private final DatagramSocket socket;
    private final Mac mac;
    Discovery(byte[] key, int port) throws GeneralSecurityException, IOException {
        mac=Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key,"HmacSHA256"));
        socket=new DatagramSocket(port);
    }
    void serve() throws IOException {
        byte[] data=new byte[53]; // one extra byte to detect oversized packets
        DatagramPacket p=new DatagramPacket(data,data.length);
        while(!socket.isClosed()){
            p.setLength(data.length);
            socket.receive(p);
            if(p.getLength()!=52 || data[0]!='N'||data[1]!='L'||data[2]!='Q'||data[3]!='1')continue;
            mac.update(data,0,20);
            if(!MessageDigest.isEqual(mac.doFinal(),Arrays.copyOfRange(data,20,52)))continue;
            data[2]='R';
            mac.update(data,0,20);
            System.arraycopy(mac.doFinal(),0,data,20,32);
            try{socket.send(p);}catch(IOException e){if(socket.isClosed())return;}
        }
    }
    public void close(){socket.close();}
}
