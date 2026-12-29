package org.videodesk.mobile;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/** Resolve a Douyin ID to a public profile URL on the phone itself (no desktop needed). */
final class DouyinLookup {
    static final String UA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
            + "(KHTML, like Gecko) Chrome/142.0.0.0 Mobile Safari/537.36";

    static JSONObject resolve(String identifier) throws Exception {
        String id = identifier == null ? "" : identifier.trim();
        if (!id.matches("[A-Za-z0-9_]{2,64}")) throw new Exception("抖音号只支持字母、数字和下划线（2-64 位）");
        URL url = new URL("https://www.iesdouyin.com/web/api/v2/user/info/?unique_id="
                + URLEncoder.encode(id, "UTF-8"));
        HttpURLConnection h = (HttpURLConnection) url.openConnection();
        h.setConnectTimeout(10000);
        h.setReadTimeout(12000);
        h.setRequestProperty("User-Agent", UA);
        h.setRequestProperty("Accept", "application/json,text/plain,*/*");
        h.setRequestProperty("Referer", "https://www.douyin.com/");
        try {
            int code = h.getResponseCode();
            if (code != 200) throw new Exception("读取抖音号失败（网络返回 " + code + "）");
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (InputStream in = h.getInputStream()) {
                byte[] buffer = new byte[8192];
                int n;
                while ((n = in.read(buffer)) != -1) {
                    out.write(buffer, 0, n);
                    if (out.size() > 1024 * 1024) throw new Exception("抖音号查询结果过大");
                }
            }
            JSONObject payload = new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            int status = payload.optInt("status_code", -1);
            if (status != 0 && status != -1) throw new Exception("未找到抖音号「" + id + "」，请确认抖音号正确，或改用主播主页链接");
            JSONObject info = payload.optJSONObject("user_info");
            if (info == null) info = payload.optJSONObject("user");
            if (info == null) throw new Exception("未找到抖音号「" + id + "」，请确认抖音号正确，或改用主播主页链接");
            String unique = info.optString("unique_id", "").toLowerCase(Locale.ROOT);
            String shortId = info.optString("short_id", "").toLowerCase(Locale.ROOT);
            String wanted = id.toLowerCase(Locale.ROOT);
            if (!wanted.equals(unique) && !wanted.equals(shortId)) {
                throw new Exception("未找到抖音号「" + id + "」，请确认抖音号正确，或改用主播主页链接");
            }
            String sec = info.optString("sec_uid", "");
            if (!sec.matches("[A-Za-z0-9_-]{8,200}")) {
                throw new Exception("抖音号「" + id + "」缺少有效的主页标识，请改用主播主页链接");
            }
            String nickname = info.optString("nickname", "").trim();
            if (nickname.isEmpty()) nickname = id;
            if (nickname.length() > 100) nickname = nickname.substring(0, 100);
            return new JSONObject()
                    .put("url", "https://www.douyin.com/user/" + sec)
                    .put("name", nickname)
                    .put("douyin_id", id);
        } finally {
            h.disconnect();
        }
    }
}