package tw.local.photoinbox;

import java.net.URI;
import java.net.URLDecoder;

/** No DNS lookups or redirects: credentials only travel to an explicit LAN IPv4. */
public final class Pairing {
    public final String base;
    public final String token;
    private Pairing(String base, String token) { this.base = base; this.token = token; }
    public static Pairing parse(String text) {
        try {
            URI uri = new URI(text.trim());
            if (!"http".equals(uri.getScheme()) || uri.getUserInfo() != null || uri.getQuery() != null)
                throw new IllegalArgumentException();
            String host = uri.getHost();
            if (host == null || !host.matches("[0-9]+\\.[0-9]+\\.[0-9]+\\.[0-9]+")) throw new IllegalArgumentException();
            String[] parts = host.split("\\."); int[] ip = new int[4];
            for (int i = 0; i < 4; i++) {
                ip[i] = Integer.parseInt(parts[i]);
                if (ip[i] > 255 || !Integer.toString(ip[i]).equals(parts[i])) throw new IllegalArgumentException();
            }
            boolean lan = ip[0] == 10 || (ip[0] == 192 && ip[1] == 168) || (ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31);
            int port = uri.getPort();
            if (!lan || port < 1 || port > 65535 || !(uri.getPath().isEmpty() || "/".equals(uri.getPath()))) throw new IllegalArgumentException();
            String token = null;
            String fragment = uri.getRawFragment();
            if (fragment == null) throw new IllegalArgumentException();
            for (String value : fragment.split("&")) if (value.startsWith("token=")) token = URLDecoder.decode(value.substring(6), "UTF-8");
            if (token == null || !token.matches("[A-Za-z0-9_-]{20,128}")) throw new IllegalArgumentException();
            return new Pairing("http://" + host + ":" + port, token);
        } catch (Exception error) {
            throw new IllegalArgumentException("這不是有效的配對連結。請掃描電腦接收頁的 QR Code，或貼上「複製手機連結」的完整內容。");
        }
    }
}
