package tw.local.photoinbox;

public class PairingTest {
    static final String TOKEN="abcdefghijklmnopqrstuvwxyz1234567890_-";
    static void reject(String url) {
        try { Pairing.parse(url); throw new AssertionError("Should reject: " + url.split("#")[0]); } catch (IllegalArgumentException expected) {}
    }
    public static void main(String[] args) {
        Pairing p=Pairing.parse("http://192.168.101.84:8765/#token="+TOKEN);
        if (!p.base.equals("http://192.168.101.84:8765") || !p.token.equals(TOKEN)) throw new AssertionError();
        Pairing.parse("http://10.1.2.10:8765/#token="+TOKEN);
        Pairing.parse("http://172.16.1.10:8765/#token="+TOKEN);
        reject("http://8.8.8.8:8765/#token="+TOKEN);
        reject("http://192.168.1.1.evil.example:8765/#token="+TOKEN);
        reject("http://username@192.168.1.1:8765/#token="+TOKEN);
        reject("http://192.168.999.1:8765/#token="+TOKEN);
        reject("http://192.168.001.1:8765/#token="+TOKEN);
        reject("http://192.168.1.1:8765/evil#token="+TOKEN);
        reject("http://192.168.1.1:8765/#token=short");
        reject("https://192.168.1.1:8765/#token="+TOKEN);
        System.out.println("Pairing parsing: 11 cases passed.");
    }
}
