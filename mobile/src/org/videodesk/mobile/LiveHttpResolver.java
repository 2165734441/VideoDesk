package org.videodesk.mobile;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.LinkedHashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Fast native fallback for Douyin live rooms.
 *
 * <p>The WebView can be stuck on a stale share shell (a v.douyin.com redirect keeps an old
 * reflow room id after the host reconnects), or simply be too slow to run the full JS
 * resolver. The public live page already embeds the FLV/HLS pull maps, so fetching it with
 * HttpURLConnection and extracting those maps lets an interrupted recording resume on its
 * own within a couple of seconds. Only an explicit online stream is returned here; offline
 * and ambiguous pages are still handled by the existing WebView resolver.</p>
 */
final class LiveHttpResolver {
    static final String UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36";
    private static final int MAX_BYTES = 4 * 1024 * 1024;
    private static final Pattern WEB_RID = Pattern.compile("\"web_?[Rr]id\"\\s*:\\s*\"(\\d{4,30})\"");

    private static final String[] ORDER_ORIGIN = {"origin", "uhd", "full_hd1", "full_hd", "original", "hd1", "hd", "sd1", "sd2", "standard", "ld1", "ld"};
    private static final String[] ORDER_HIGH = {"hd1", "hd", "full_hd1", "origin", "sd1", "sd2", "standard", "ld1", "ld"};
    private static final String[] ORDER_STANDARD = {"sd1", "sd2", "standard", "sd", "hd1", "hd", "origin", "ld1", "ld"};
    private static final String[] ORDER_LOW = {"sd2", "sd1", "ld1", "ld", "standard", "sd", "hd1", "hd", "origin"};

    private LiveHttpResolver() {}

    /** Returns an online result with stream_url/hls_url/page_url, or null to let WebView decide. */
    static JSONObject resolve(String rawUrl, String quality, String cookie) {
        try {
            String url = rawUrl == null ? "" : rawUrl.trim();
            String host = new URL(url).getHost();
            host = host == null ? "" : host.toLowerCase(Locale.ROOT);
            if (!(host.equals("live.douyin.com") || host.equals("v.douyin.com") || host.equals("webcast.amemv.com")
                    || host.equals("www.douyin.com") || host.equals("douyin.com") || host.equals("m.douyin.com"))) {
                return null;
            }
            Fetch first = fetch(url, cookie);
            if (first == null) return null;
            JSONObject result = parse(first.html, quality);
            if (result != null) {
                result.put("page_url", first.url);
                return result;
            }
            // A share link can redirect to a reflow URL whose room id is stale after the host
            // reconnects. The same page still names the host's stable room id (webRid), so use
            // the canonical live page to get the currently published stream maps.
            Matcher m = WEB_RID.matcher(first.html);
            if (m.find()) {
                String live = "https://live.douyin.com/" + m.group(1);
                Fetch second = fetch(live, cookie);
                if (second != null) {
                    JSONObject liveResult = parse(second.html, quality);
                    if (liveResult != null) {
                        liveResult.put("page_url", second.url);
                        return liveResult;
                    }
                }
            }
        } catch (Exception ignored) {}
        return null;
    }

    private static final class Fetch {
        final String url, html;
        Fetch(String url, String html) { this.url = url; this.html = html; }
    }

    private static Fetch fetch(String rawUrl, String cookie) {
        HttpURLConnection connection = null;
        try {
            URL url = new URL(rawUrl);
            String protocol = url.getProtocol();
            if (!"http".equals(protocol) && !"https".equals(protocol)) return null;
            connection = (HttpURLConnection) url.openConnection();
            connection.setInstanceFollowRedirects(true);
            connection.setConnectTimeout(5000);
            connection.setReadTimeout(8000);
            connection.setRequestProperty("User-Agent", UA);
            connection.setRequestProperty("Accept-Language", "zh-CN,zh;q=0.9");
            connection.setRequestProperty("Referer", "https://live.douyin.com/");
            if (cookie != null && !cookie.isEmpty()) connection.setRequestProperty("Cookie", cookie);
            if (connection.getResponseCode() != 200) return null;
            String finalUrl = connection.getURL().toString();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (InputStream in = connection.getInputStream()) {
                byte[] buffer = new byte[65536];
                int total = 0, n;
                while (total < MAX_BYTES && (n = in.read(buffer, 0, Math.min(buffer.length, MAX_BYTES - total))) > 0) {
                    out.write(buffer, 0, n);
                    total += n;
                }
            }
            return new Fetch(finalUrl, out.toString("UTF-8"));
        } catch (Exception ignored) {
            return null;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    /** Parse one JSON-escaped live page and return its published stream maps. */
    static JSONObject parse(String html, String quality) {
        if (html == null || html.isEmpty()) return null;
        String raw = html.replace("\\\"", "\"").replace("\\u0026", "&").replace("\\/", "/");
        Map<String, String> flv = extractMap(raw, "flv_pull_url", "flvPullUrl");
        Map<String, String> hls = extractMap(raw, "hls_pull_url_map", "hlsPullUrlMap");
        String stream = pick(flv, quality);
        String hlsUrl = pick(hls, quality);
        if (stream.isEmpty() && hlsUrl.isEmpty()) return null;
        try {
            JSONObject result = new JSONObject();
            result.put("state", "online");
            result.put("stream_url", stream);
            result.put("hls_url", hlsUrl);
            return result;
        } catch (Exception ignored) {
            return null;
        }
    }

    private static Map<String, String> extractMap(String raw, String... labels) {
        Map<String, String> values = new LinkedHashMap<>();
        for (String label : labels) {
            Pattern block = Pattern.compile("\"" + Pattern.quote(label) + "\"\\s*:\\s*\\{([^}]*)\\}");
            Matcher bm = block.matcher(raw);
            while (bm.find()) {
                Matcher item = Pattern.compile("\"([^\"]+)\"\\s*:\\s*\"(https?:[^\"]+)\"").matcher(bm.group(1));
                while (item.find()) {
                    String key = item.group(1).toLowerCase(Locale.ROOT);
                    String value = item.group(2);
                    if (key.contains("h265") || key.contains("hevc")) continue;
                    if (Pattern.compile("(?:codec|vcodec)=h?265", Pattern.CASE_INSENSITIVE).matcher(value).find()) continue;
                    if (label.toLowerCase(Locale.ROOT).contains("hls")) {
                        if (!value.contains(".m3u8")) continue;
                    } else if (!value.contains(".flv")) {
                        continue;
                    }
                    if (!values.containsKey(key)) values.put(key, value);
                }
            }
        }
        return values;
    }

    private static String pick(Map<String, String> values, String quality) {
        if (values.isEmpty()) return "";
        String[] order;
        switch (quality == null ? "" : quality) {
            case "origin": order = ORDER_ORIGIN; break;
            case "high": order = ORDER_HIGH; break;
            case "low": order = ORDER_LOW; break;
            default: order = ORDER_STANDARD;
        }
        for (String key : order) {
            String value = values.get(key);
            if (value != null && !value.isEmpty()) return value;
        }
        for (String value : values.values()) if (value != null && !value.isEmpty()) return value;
        return "";
    }
}
