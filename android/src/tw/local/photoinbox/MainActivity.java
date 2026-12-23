package tw.local.photoinbox;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.database.Cursor;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.provider.OpenableColumns;
import android.view.Gravity;
import android.view.View;
import android.view.WindowManager;
import android.widget.*;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.*;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.util.UUID;
import java.util.Locale;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

public class MainActivity extends Activity {
    static final int GREEN = Color.rgb(35,78,63), BG = Color.rgb(245,244,239), MUTED = Color.rgb(107,123,105);
    static final int SCAN = 40, PICK = 41, CAMERA = 42, PERMISSION = 43;
    static final long MAX_PHOTO = 40L * 1024 * 1024, MAX_VIDEO = 1024L * 1024 * 1024;
    static int activeUploads;
    final Handler main = new Handler(Looper.getMainLooper());
    final ExecutorService uploads = Executors.newSingleThreadExecutor(), network = Executors.newSingleThreadExecutor();
    final AtomicBoolean refreshing = new AtomicBoolean(false);
    Pairing connection;
    SharedPreferences prefs;
    LinearLayout root, pairingBox, sender, queue, recent;
    TextView status, address, totals;
    EditText linkInput;
    Button switchButton;
    Uri cameraUri;
    int permissionAction, pending;
    boolean connecting;
    int photoOffset;
    Button previousPhotos, nextPhotos;
    // AI modeling tasks (phone → PC agent → Fusion)
    static final int MAX_TASK_PHOTOS = 6;
    final LinkedHashMap<String,String> taskPhotos = new LinkedHashMap<>();
    final AtomicBoolean tasksRefreshing = new AtomicBoolean(false);
    static final String TASK_HINT = "例如：照片是一個收納盒，畫出外型，外尺寸 120×80×50 mm，壁厚 2 mm";
    static final String FOLLOW_UP_HINT = "例如：厚度改成 28 mm、USB-C 孔往上移 2 mm";
    LinearLayout aiCard, taskList, followUpBar;
    TextView taskPhotoLabel, followUpLabel;
    EditText promptInput;
    CheckBox autoRun;
    Button submitTaskButton;
    String pendingTaskId;
    String followUpId; // 補充：the task this new instruction continues (null = new task)
    boolean resumed;
    final Runnable taskPoll = () -> { if (resumed && connection != null) refreshTasks(); };

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("connection", MODE_PRIVATE);
        if (state != null) { String uri = state.getString("cameraUri"); if (uri != null) cameraUri = Uri.parse(uri); }
        try { connection = Pairing.parse(prefs.getString("pairing", "")); } catch (Exception ignored) {}
        buildUi();
        if (connection != null) refresh();
    }
    @Override protected void onSaveInstanceState(Bundle state) {
        if (cameraUri != null) state.putString("cameraUri", cameraUri.toString());
        super.onSaveInstanceState(state);
    }
    int dp(int value) { return (int)(value * getResources().getDisplayMetrics().density + .5f); }
    TextView text(String value, int size, int color, boolean bold) {
        TextView view = new TextView(this); view.setText(value); view.setTextSize(size); view.setTextColor(color);
        if (bold) view.setTypeface(null, Typeface.BOLD); view.setLineSpacing(dp(3),1); return view;
    }
    GradientDrawable background(int color, int radius) {
        GradientDrawable drawable = new GradientDrawable(); drawable.setColor(color); drawable.setCornerRadius(dp(radius)); return drawable;
    }
    LinearLayout column() { LinearLayout view = new LinearLayout(this); view.setOrientation(LinearLayout.VERTICAL); return view; }
    LinearLayout card() {
        LinearLayout view = column(); view.setPadding(dp(20),dp(22),dp(20),dp(22)); view.setBackground(background(Color.rgb(255,254,249),18));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1,-2); params.setMargins(0,dp(18),0,0); root.addView(view,params); return view;
    }
    Button button(String title, boolean filled, LinearLayout parent, View.OnClickListener action) {
        Button button = new Button(this); button.setText(title); button.setTextSize(16); button.setAllCaps(false); button.setTextColor(filled ? Color.WHITE : GREEN);
        button.setBackground(background(filled ? GREEN : Color.rgb(232,238,225),12)); button.setMinHeight(dp(54)); button.setPadding(dp(12),dp(12),dp(12),dp(12));
        LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(-1,-2); params.topMargin = dp(12); parent.addView(button,params); button.setOnClickListener(action); return button;
    }
    void space(LinearLayout parent, int height) { View view = new View(this); parent.addView(view,new LinearLayout.LayoutParams(1,dp(height))); }
    void buildUi() {
        ScrollView scroll = new ScrollView(this); scroll.setFillViewport(true); scroll.setBackgroundColor(BG);
        root = column(); root.setPadding(dp(22),dp(18),dp(22),dp(30)); scroll.addView(root); setContentView(scroll);
        scroll.setOnApplyWindowInsetsListener((view,insets) -> { view.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom()); return insets; });
        root.addView(text("隨拍傳  /  PHOTO INBOX",18,GREEN,true));
        status = text("尚未連接電腦",12,MUTED,false); space(root,8); root.addView(status); space(root,26);
        root.addView(text("拍下來，\n直接傳過來。",34,GREEN,true)); space(root,12);
        root.addView(text("照片與影片直接存到你的電腦。\n手機與電腦請連上同一個 Wi-Fi。",14,MUTED,false));
        pairingBox = card(); pairingBox.addView(text("01 / 與電腦配對",12,MUTED,true));
        button("掃描電腦 QR Code",true,pairingBox,v -> withCamera(SCAN));
        linkInput = new EditText(this); linkInput.setHint("或貼上完整配對連結"); linkInput.setTextSize(13); linkInput.setSingleLine(true); linkInput.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_VARIATION_URI); linkInput.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO);
        pairingBox.addView(linkInput,new LinearLayout.LayoutParams(-1,dp(56)));
        button("貼上並連線",false,pairingBox,v -> {
            String input = linkInput.getText().toString().trim();
            if (input.isEmpty()) { ClipboardManager cb = (ClipboardManager)getSystemService(CLIPBOARD_SERVICE); if (cb.hasPrimaryClip()) input = cb.getPrimaryClip().getItemAt(0).coerceToText(this).toString(); }
            pair(input);
        });
        pairingBox.addView(text("電腦開啟接收器 → 掃碼配對。\n只在首次連線或電腦位址變更時需要配對。",12,MUTED,false));
        sender = card(); sender.addView(text("02 / 拍照或選取檔案",12,MUTED,true));
        address = text("",12,MUTED,false); space(sender,8); sender.addView(address);
        button("◎  拍一張照片",true,sender,v -> withCamera(CAMERA));
        button("＋  選取照片或影片",false,sender,v -> choose());
        space(sender,12); sender.addView(text("照片最多 40 MiB，MP4／MOV 最多 1 GiB。\n切換 App 或鎖屏時可繼續傳送。",12,MUTED,false));
        queue = column(); sender.addView(queue);
        switchButton = button("重新配對電腦",false,sender,v -> { if (pending == 0) { pairingBox.setVisibility(View.VISIBLE); linkInput.setText(""); } });
        recent = card(); totals = text("03 / 電腦已收到",17,GREEN,true); recent.addView(totals);
        button("重新整理接收紀錄",false,recent,v -> { photoOffset=0; refresh(); });
        previousPhotos = button("上一頁",false,recent,v -> { if (!refreshing.get()) { photoOffset=Math.max(0,photoOffset-12); refresh(); } });
        nextPhotos = button("下一頁",false,recent,v -> { if (!refreshing.get()) { photoOffset+=12; refresh(); } });
        aiCard = card(); aiCard.addView(text("04 / 交給 AI 建模",12,MUTED,true));
        aiCard.addView(text("寫下要畫什麼（照片可省略），電腦上的 Claude 會在 Fusion 建模。\n要補充或修改，點下方任務 →「補充／修改這個任務」。",13,MUTED,false));
        followUpBar = column(); followUpBar.setVisibility(View.GONE); aiCard.addView(followUpBar);
        space(followUpBar,10); followUpLabel = text("",14,GREEN,true); followUpBar.addView(followUpLabel);
        button("取消補充（改成新任務）",false,followUpBar,v -> setFollowUp(null,null));
        taskPhotoLabel = text("",13,GREEN,false); space(aiCard,10); aiCard.addView(taskPhotoLabel); updateTaskPhotoLabel();
        button("選擇已傳送的照片（最多 6 張）",false,aiCard,v -> pickTaskPhotos());
        promptInput = new EditText(this); promptInput.setHint(TASK_HINT);
        promptInput.setTextSize(14); promptInput.setMinLines(3); promptInput.setMaxLines(8); promptInput.setGravity(Gravity.TOP);
        promptInput.setInputType(android.text.InputType.TYPE_CLASS_TEXT | android.text.InputType.TYPE_TEXT_FLAG_MULTI_LINE | android.text.InputType.TYPE_TEXT_FLAG_CAP_SENTENCES);
        promptInput.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(4000)});
        LinearLayout.LayoutParams promptParams = new LinearLayout.LayoutParams(-1,-2); promptParams.topMargin = dp(12); aiCard.addView(promptInput,promptParams);
        autoRun = new CheckBox(this); autoRun.setText("立即自動執行（電腦需先在接收頁允許）"); autoRun.setTextSize(13); autoRun.setTextColor(GREEN); aiCard.addView(autoRun);
        aiCard.addView(text("不勾選：任務排隊，等你在電腦的 Claude Code 領取。",12,MUTED,false));
        submitTaskButton = button("送出任務",true,aiCard,v -> submitTask());
        button("重新整理任務",false,aiCard,v -> refreshTasks());
        taskList = column(); aiCard.addView(taskList);
        space(root,22); root.addView(text("隨拍傳 " + versionName() + " · 區域網路直傳",11,MUTED,false));
        updateConnectionUi();
    }
    String versionName() {
        try { return getPackageManager().getPackageInfo(getPackageName(),0).versionName; } catch (Exception e) { return ""; }
    }
    void updateConnectionUi() {
        boolean paired = connection != null;
        pairingBox.setVisibility(paired ? View.GONE : View.VISIBLE); sender.setVisibility(paired ? View.VISIBLE : View.GONE); recent.setVisibility(paired ? View.VISIBLE : View.GONE);
        aiCard.setVisibility(paired ? View.VISIBLE : View.GONE);
        if (paired) { address.setText(connection.base); status.setText("正在連接電腦…"); }
    }
    void message(String value) { if (!isFinishing() && !isDestroyed()) new AlertDialog.Builder(this).setTitle("隨拍傳").setMessage(value).setPositiveButton("知道了",null).show(); }
    void pair(String value) {
        if (pending != 0) { message("請等檔案傳送完再切換電腦。"); return; }
        if (connecting) return;
        final Pairing next;
        try { next = Pairing.parse(value); } catch (Exception e) { message(e.getMessage()); return; }
        connecting = true; status.setText("正在驗證配對…");
        network.execute(() -> {
            try {
                readJson(next,"/api/photos");
                main.post(() -> { connection = next; prefs.edit().putString("pairing",next.base + "/#token=" + next.token).apply(); linkInput.setText(""); connecting = false; taskPhotos.clear(); updateTaskPhotoLabel(); updateConnectionUi(); refresh(); refreshTasks(); });
            } catch (Exception e) { main.post(() -> { connecting = false; status.setText("配對尚未完成"); message(error(e)); }); }
        });
    }
    void withCamera(int action) {
        permissionAction = action;
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) { requestPermissions(new String[]{Manifest.permission.CAMERA},PERMISSION); return; }
        if (action == SCAN) startActivityForResult(new Intent(this,ScanActivity.class),SCAN); else takePhoto();
    }
    @Override public void onRequestPermissionsResult(int request, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(request,permissions,results);
        if (request == PERMISSION && results.length > 0 && results[0] == PackageManager.PERMISSION_GRANTED) withCamera(permissionAction);
        else message("拍照與掃碼需要相機權限；也可以貼上配對連結，並選取照片或影片照片。");
    }
    void takePhoto() {
        try {
            File folder = new File(getCacheDir(),"camera"); folder.mkdirs();
            File file = new File(folder,UUID.randomUUID() + ".jpg"); file.createNewFile(); cameraUri = CaptureProvider.uri(file);
            Intent intent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT,cameraUri);
            intent.addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            intent.setClipData(ClipData.newRawUri("photo",cameraUri)); startActivityForResult(intent,CAMERA);
        } catch (Exception e) { message("無法開啟系統相機，請改用相簿選取。"); }
    }
    void choose() {
        Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*")
            .putExtra(Intent.EXTRA_MIME_TYPES, new String[]{"image/*", "video/mp4", "video/quicktime"}).addCategory(Intent.CATEGORY_OPENABLE).putExtra(Intent.EXTRA_ALLOW_MULTIPLE,true);
        try { startActivityForResult(intent,PICK); } catch (Exception e) { message("找不到可選取檔案的應用程式。"); }
    }
    @Override protected void onActivityResult(int request,int result,Intent data) {
        super.onActivityResult(request,result,data);
        if (result != RESULT_OK) return;
        if (request == SCAN && data != null) pair(data.getStringExtra("pairing"));
        if (request == CAMERA && cameraUri != null) { enqueue(cameraUri); cameraUri = null; }
        if (request == PICK && data != null) {
            ClipData clip = data.getClipData();
            if (clip != null) { for (int i=0;i<clip.getItemCount();i++) enqueue(clip.getItemAt(i).getUri()); }
            else if (data.getData() != null) enqueue(data.getData());
        }
    }
    class Job {
        final String id = UUID.randomUUID().toString(); final Uri uri; final Pairing target;
        String name = "photo.jpg"; File file; TextView label; ProgressBar progress; Button retry;
        Job(Uri uri,Pairing target) { this.uri = uri; this.target = target; }
    }
    void enqueue(Uri uri) {
        if (connection == null) return;
        Job job = new Job(uri,connection);
        try (Cursor cursor = getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)) {
            if (cursor != null && cursor.moveToFirst() && !cursor.isNull(0)) job.name = cursor.getString(0);
        } catch (Exception ignored) {}
        LinearLayout row = column(); space(queue,16); queue.addView(row);
        job.label = text(job.name + "\n等待傳送",12,GREEN,false); row.addView(job.label);
        job.progress = new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal); job.progress.setMax(100); row.addView(job.progress,new LinearLayout.LayoutParams(-1,dp(10)));
        job.retry = button("重試傳送",false,row,v -> submit(job)); job.retry.setVisibility(View.GONE);
        submit(job);
    }
    static boolean hasActiveUploads() { return activeUploads > 0; }

    void pendingChanged(int delta) {
        if (delta > 0 && activeUploads == 0) {
            try {
                startForegroundService(new Intent(this, UploadService.class));
            } catch (IllegalStateException e) {
                Toast.makeText(this,"請保持 App 開啟，直到傳送完成",Toast.LENGTH_LONG).show();
            }
        }
        activeUploads += delta;
        if (activeUploads == 0) UploadService.stopIfIdle();
        pending += delta; switchButton.setEnabled(pending == 0);
        if (pending > 0) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }
    void submit(Job job) {
        job.retry.setVisibility(View.GONE); job.label.setText(job.name + "\n等待傳送"); pendingChanged(1);
        uploads.execute(() -> {
            try {
                String filename = job.name.toLowerCase(Locale.ROOT);
                boolean video = filename.endsWith(".mp4") || filename.endsWith(".mov");
                long limit = video ? MAX_VIDEO : MAX_PHOTO;
                String limitMessage = video ? "單部影片上限 1 GiB" : "單張照片上限 40 MiB";
                if (job.file == null) {
                    main.post(() -> job.label.setText(job.name + "\n正在準備原檔…"));
                    File dir = new File(getCacheDir(),"uploads"); dir.mkdirs(); File staged = new File(dir,job.id + ".upload");
                    try (InputStream in = getContentResolver().openInputStream(job.uri); OutputStream out = new FileOutputStream(staged)) {
                        if (in == null) throw new IOException("無法開啟檔案");
                        byte[] buffer = new byte[65536]; int read; long total = 0;
                        while ((read=in.read(buffer)) != -1) { total += read; if (total > limit) throw new IOException(limitMessage); out.write(buffer,0,read); }
                        if (total == 0) throw new IOException("檔案是空的");
                    } catch (Exception e) { staged.delete(); throw e; }
                    job.file = staged;
                }
                HttpURLConnection conn = open(job.target,"/api/uploads/" + job.id);
                try {
                    conn.setRequestMethod("PUT"); conn.setDoOutput(true); conn.setReadTimeout(180000);
                    conn.setRequestProperty("Content-Type","application/octet-stream"); conn.setRequestProperty("X-File-Name",URLEncoder.encode(job.name,"UTF-8").replace("+","%20"));
                    conn.setFixedLengthStreamingMode(job.file.length());
                    try (InputStream in = new FileInputStream(job.file); OutputStream out = conn.getOutputStream()) {
                        byte[] buffer = new byte[65536]; int read,previous=-1; long sent=0;
                        while ((read=in.read(buffer)) != -1) {
                            out.write(buffer,0,read); sent += read; int pct=(int)(sent*100/job.file.length());
                            if (pct != previous) { previous = pct; main.post(() -> { job.progress.setProgress(pct); job.label.setText(job.name + (pct==100 ? "\n電腦正在確認…" : "\n傳送中 " + pct + "%")); }); }
                        }
                    }
                    response(conn);
                } finally { conn.disconnect(); }
                job.file.delete(); job.file = null;
                main.post(() -> { pendingChanged(-1); if (isDestroyed()) return; job.label.setText(job.name + "\n✓ 電腦已收到"); job.progress.setProgress(100); refresh(); });
            } catch (Exception e) {
                if (job.file != null) { job.file.delete(); job.file = null; }
                String detail=error(e); main.post(() -> { pendingChanged(-1); if (isDestroyed()) return; job.label.setText(job.name + "\n" + detail); job.retry.setVisibility(View.VISIBLE); });
            }
        });
    }
    static HttpURLConnection open(Pairing target,String path) throws IOException {
        HttpURLConnection connection = (HttpURLConnection)new URL(target.base + path).openConnection();
        connection.setInstanceFollowRedirects(false); connection.setConnectTimeout(8000); connection.setReadTimeout(20000);
        connection.setRequestProperty("Authorization","Bearer " + target.token); return connection;
    }
    static byte[] response(HttpURLConnection connection) throws Exception {
        int status = connection.getResponseCode(); InputStream stream = status >= 200 && status < 300 ? connection.getInputStream() : connection.getErrorStream();
        ByteArrayOutputStream data = new ByteArrayOutputStream();
        if (stream != null) try (InputStream in = stream) { byte[] buffer=new byte[8192]; int read; while ((read=in.read(buffer)) != -1) { if (data.size()+read > 2*1024*1024) throw new IOException("回應資料過大"); data.write(buffer,0,read); } }
        if (status < 200 || status >= 300) {
            String detail="電腦回應錯誤 " + status;
            try { detail=new JSONObject(data.toString("UTF-8")).optString("detail",detail); } catch (Exception ignored) {}
            throw new IOException(detail);
        }
        return data.toByteArray();
    }
    static JSONObject readJson(Pairing target,String path) throws Exception {
        HttpURLConnection connection = open(target,path);
        try { return new JSONObject(new String(response(connection),"UTF-8")); } finally { connection.disconnect(); }
    }
    String error(Exception error) {
        if (error instanceof java.net.ConnectException || error instanceof java.net.SocketTimeoutException || error instanceof java.net.NoRouteToHostException) return "連不上電腦。請確認接收器已開啟、手機與電腦在同一 Wi-Fi；IP 變更時請重新配對。";
        return error.getMessage() != null ? error.getMessage() : "傳送失敗，請稍後重試";
    }
    void showPhoto(Pairing target,String id,String name,String dimensions,boolean video) {
        String kind = video ? "影片" : "照片";
        android.app.Dialog dialog=new android.app.Dialog(this);
        LinearLayout body=column(); body.setBackgroundColor(BG); body.setPadding(dp(20),dp(24),dp(20),dp(20));
        body.addView(text(name,18,GREEN,true)); body.addView(text(dimensions + " · 電腦上的" + kind,12,MUTED,false));
        TextView detail=text("正在載入預覽…",13,MUTED,false); body.addView(detail);
        ImageView image=new ImageView(this); image.setScaleType(ImageView.ScaleType.FIT_CENTER);
        VideoView player = new VideoView(this);
        if (video) {
            FrameLayout playback = new FrameLayout(this);
            playback.addView(player, new FrameLayout.LayoutParams(-1,-1,Gravity.CENTER));
            body.addView(playback,new LinearLayout.LayoutParams(-1,0,1));
            dialog.setOnDismissListener(d -> player.stopPlayback());
        } else {
            body.addView(image,new LinearLayout.LayoutParams(-1,0,1));
        }
        button("刪除電腦上的" + kind,false,body,v -> {
            new AlertDialog.Builder(this).setTitle("刪除這個已傳送的檔案？")
                .setMessage("「" + name + "」會從電腦接收清單移除，並移到電腦的照片回收區。\n\n不會刪除手機相簿原檔。")
                .setNegativeButton("取消",null).setPositiveButton("刪除",(confirm,which) -> {
                    if (video) player.stopPlayback();
                    detail.setText("正在刪除…");
                    network.execute(() -> {
                        try {
                            HttpURLConnection conn=open(target,"/api/photos/"+id);
                            try { conn.setRequestMethod("DELETE"); response(conn); } finally { conn.disconnect(); }
                            main.post(() -> { if (isDestroyed()) return; dialog.dismiss(); photoOffset=0; refresh(); Toast.makeText(this,"已移到電腦照片回收區",Toast.LENGTH_SHORT).show(); });
                        } catch(Exception e) { main.post(() -> { if (isDestroyed()) return; detail.setText("刪除未完成，可重試"); message(error(e)); }); }
                    });
                }).show();
        });
        if (!video) button("加入 AI 建模任務的照片",false,body,v -> { if (addTaskPhoto(id,name)) dialog.dismiss(); });
        button("關閉預覽",true,body,v -> dialog.dismiss());
        dialog.setContentView(body); dialog.show(); dialog.getWindow().setLayout(-1,-1);
        if (video) {
            MediaController controls = new MediaController(this);
            player.setMediaController(controls);
            player.setOnPreparedListener(media -> detail.setText("點選影片可顯示播放控制。"));
            player.setOnErrorListener((media, what, extra) -> {
                detail.setText("無法播放，請確認連線，或在電腦開啟原檔。");
                return true;
            });
            Map<String,String> headers = new HashMap<>();
            headers.put("Authorization", "Bearer " + target.token);
            headers.put("android-allow-cross-domain-redirect", "0");
            player.setVideoURI(Uri.parse(target.base + "/api/photos/" + id + "/preview"), headers);
            player.start();
            return;
        }
        network.execute(() -> {
            try {
                HttpURLConnection conn=open(target,"/api/photos/"+id+"/preview"); Bitmap bitmap;
                try { byte[] bytes=response(conn); bitmap=BitmapFactory.decodeByteArray(bytes,0,bytes.length); } finally { conn.disconnect(); }
                if (bitmap==null) throw new IOException("照片預覽無法讀取");
                main.post(() -> { if (!isDestroyed() && dialog.isShowing()) { image.setImageBitmap(bitmap); detail.setText("預覽圖最長邊 1600 像素；電腦保留原檔。"); } });
            } catch(Exception e) { main.post(() -> { if (!isDestroyed() && dialog.isShowing()) detail.setText(error(e)); }); }
        });
    }
    void refresh() {
        final Pairing target=connection;
        if (target == null || isDestroyed() || !refreshing.compareAndSet(false,true)) return;
        network.execute(() -> {
            try {
                JSONObject result=readJson(target,"/api/photos?limit=12&offset="+photoOffset); JSONArray items=result.getJSONArray("items");
                main.post(() -> {
                    if (connection != target || isDestroyed()) return;
                    status.setText("● 電腦已連線"); totals.setText("電腦已收到 " + result.optInt("count") + " 個檔案");
                    previousPhotos.setEnabled(photoOffset>0); nextPhotos.setEnabled(photoOffset+12<result.optInt("count"));
                    while (recent.getChildCount()>4) recent.removeViewAt(4);
                    if (result.optInt("count")==0) recent.addView(text("還沒有檔案，可以拍照或選取照片與影片。",14,MUTED,false));
                });
                for (int i=0;i<items.length();i++) {
                    JSONObject item=items.getJSONObject(i); String id=item.getString("id"); String name=item.getString("name"); boolean video = item.optString("media_type").startsWith("video/");
                    String meta = video
                        ? String.format(Locale.ROOT, "影片 · %.1f MiB", item.getLong("bytes") / (1024.0 * 1024))
                        : item.getInt("width") + " × " + item.getInt("height");
                    Bitmap bitmap=null;
                    HttpURLConnection conn=open(target,"/api/photos/" + item.getString("id") + "/thumbnail");
                    try { byte[] bytes=response(conn); bitmap=BitmapFactory.decodeByteArray(bytes,0,bytes.length); } catch (Exception ignored) {} finally { conn.disconnect(); }
                    final Bitmap preview=bitmap;
                    main.post(() -> {
                        if (connection != target || isDestroyed()) return;
                        LinearLayout row=new LinearLayout(this); row.setGravity(Gravity.CENTER_VERTICAL); row.setPadding(0,dp(14),0,0);
                        if (preview!=null) { ImageView image=new ImageView(this); image.setImageBitmap(preview); image.setScaleType(ImageView.ScaleType.CENTER_CROP); row.addView(image,new LinearLayout.LayoutParams(dp(64),dp(64))); }
                        TextView label=text(name + "\n" + meta + "\n點選預覽／刪除",12,MUTED,false); label.setPadding(dp(12),0,0,0); row.addView(label,new LinearLayout.LayoutParams(0,-2,1)); recent.addView(row);
                        row.setOnClickListener(v -> showPhoto(target,id,name,meta,video)); row.setContentDescription(name+"，點選預覽或刪除");
                    });
                }
            } catch (Exception e) { main.post(() -> { if (connection==target) status.setText("電腦離線 · 請確認 Wi-Fi 與接收器"); }); }
            finally { refreshing.set(false); }
        });
    }
    // ── AI modeling tasks ────────────────────────────────────────────────────
    static JSONObject sendJson(Pairing target,String method,String path,JSONObject body) throws Exception {
        HttpURLConnection conn = open(target,path);
        try {
            conn.setRequestMethod(method);
            byte[] bytes = (body == null ? new JSONObject() : body).toString().getBytes("UTF-8");
            conn.setDoOutput(true); conn.setRequestProperty("Content-Type","application/json; charset=utf-8"); conn.setFixedLengthStreamingMode(bytes.length);
            try (OutputStream out = conn.getOutputStream()) { out.write(bytes); }
            return new JSONObject(new String(response(conn),"UTF-8"));
        } finally { conn.disconnect(); }
    }
    void updateTaskPhotoLabel() {
        if (taskPhotos.isEmpty()) { taskPhotoLabel.setText(followUpId != null ? "未選新照片：沿用上一個任務的照片" : "未選照片（可以只送文字）"); return; }
        StringBuilder names = new StringBuilder("已選 " + taskPhotos.size() + " 張：");
        for (String name : taskPhotos.values()) names.append("\n· ").append(name);
        taskPhotoLabel.setText(names);
    }
    boolean addTaskPhoto(String id,String name) {
        if (!taskPhotos.containsKey(id) && taskPhotos.size() >= MAX_TASK_PHOTOS) { message("一個任務最多 6 張照片。"); return false; }
        taskPhotos.put(id,name); updateTaskPhotoLabel();
        Toast.makeText(this,"已加入 AI 任務照片（" + taskPhotos.size() + " 張）",Toast.LENGTH_SHORT).show(); return true;
    }
    void pickTaskPhotos() {
        final Pairing target = connection;
        if (target == null) return;
        Toast.makeText(this,"正在讀取電腦上的照片…",Toast.LENGTH_SHORT).show();
        network.execute(() -> {
            try {
                JSONArray items = readJson(target,"/api/photos?limit=24").getJSONArray("items");
                java.util.List<String[]> photos = new java.util.ArrayList<>(); java.util.List<Bitmap> thumbs = new java.util.ArrayList<>();
                for (int i=0;i<items.length();i++) {
                    JSONObject item = items.getJSONObject(i);
                    if (!"image".equals(item.optString("media_type","image"))) continue;
                    Bitmap bitmap = null; HttpURLConnection conn = open(target,"/api/photos/" + item.getString("id") + "/thumbnail");
                    try { byte[] bytes = response(conn); bitmap = BitmapFactory.decodeByteArray(bytes,0,bytes.length); } catch (Exception ignored) {} finally { conn.disconnect(); }
                    photos.add(new String[]{item.getString("id"),item.getString("name")}); thumbs.add(bitmap);
                }
                main.post(() -> { if (!isDestroyed()) showPhotoPicker(photos,thumbs); });
            } catch (Exception e) { main.post(() -> message(error(e))); }
        });
    }
    void showPhotoPicker(java.util.List<String[]> photos,java.util.List<Bitmap> thumbs) {
        if (photos.isEmpty()) { message("電腦上還沒有照片。請先用「02 / 拍照或選取檔案」傳照片。"); return; }
        final LinkedHashMap<String,String> chosen = new LinkedHashMap<>(taskPhotos);
        LinearLayout list = column(); list.setPadding(dp(16),dp(8),dp(16),dp(8));
        for (int i=0;i<photos.size();i++) {
            final String id = photos.get(i)[0], name = photos.get(i)[1];
            LinearLayout row = new LinearLayout(this); row.setGravity(Gravity.CENTER_VERTICAL); row.setPadding(0,dp(6),0,dp(6));
            CheckBox box = new CheckBox(this); box.setChecked(chosen.containsKey(id)); row.addView(box);
            if (thumbs.get(i) != null) { ImageView image = new ImageView(this); image.setImageBitmap(thumbs.get(i)); image.setScaleType(ImageView.ScaleType.CENTER_CROP); row.addView(image,new LinearLayout.LayoutParams(dp(56),dp(56))); }
            TextView label = text(name,12,GREEN,false); label.setPadding(dp(10),0,0,0); row.addView(label,new LinearLayout.LayoutParams(0,-2,1));
            box.setOnCheckedChangeListener((view,checked) -> {
                if (checked && !chosen.containsKey(id) && chosen.size() >= MAX_TASK_PHOTOS) { view.setChecked(false); Toast.makeText(this,"最多 6 張",Toast.LENGTH_SHORT).show(); return; }
                if (checked) chosen.put(id,name); else chosen.remove(id);
            });
            row.setOnClickListener(v -> box.toggle());
            list.addView(row);
        }
        ScrollView scroll = new ScrollView(this); scroll.addView(list);
        new AlertDialog.Builder(this).setTitle("選擇給 AI 看的照片").setView(scroll).setNegativeButton("取消",null)
            .setPositiveButton("完成",(d,w) -> { taskPhotos.clear(); taskPhotos.putAll(chosen); updateTaskPhotoLabel(); }).show();
    }
    void setFollowUp(String id,String prompt) {
        followUpId = id; pendingTaskId = null; // a different target is a different task
        if (id == null) { followUpBar.setVisibility(View.GONE); promptInput.setHint(TASK_HINT); }
        else {
            String brief = prompt == null ? "" : (prompt.length() > 30 ? prompt.substring(0,30) + "…" : prompt);
            followUpLabel.setText("↳ 補充這個任務：\n" + brief); followUpBar.setVisibility(View.VISIBLE);
            promptInput.setHint(FOLLOW_UP_HINT); promptInput.requestFocus();
        }
        updateTaskPhotoLabel();
    }
    void submitTask() {
        final Pairing target = connection;
        String prompt = promptInput.getText().toString().trim();
        if (target == null) return;
        if (prompt.isEmpty()) { message(followUpId != null ? "請寫下要補充或修改什麼，例如：厚度改成 28 mm。" : "請寫下要 AI 畫什麼，例如尺寸、哪些部分要做出來。"); return; }
        if (pendingTaskId == null) pendingTaskId = UUID.randomUUID().toString(); // same id on retry: no duplicate task
        final String taskId = pendingTaskId, parentId = followUpId;
        final boolean auto = autoRun.isChecked();
        submitTaskButton.setEnabled(false); submitTaskButton.setText("正在送出…");
        network.execute(() -> {
            try {
                JSONObject body = new JSONObject().put("id",taskId).put("prompt",prompt).put("auto",auto).put("photo_ids",new JSONArray(new java.util.ArrayList<>(taskPhotos.keySet())));
                if (parentId != null) body.put("parent_id",parentId);
                JSONObject task = sendJson(target,"POST","/api/tasks",body);
                main.post(() -> {
                    pendingTaskId = null; submitTaskButton.setEnabled(true); submitTaskButton.setText("送出任務");
                    if (isDestroyed()) return;
                    promptInput.setText(""); taskPhotos.clear(); setFollowUp(null,null);
                    if (task.optBoolean("auto_disabled")) message("電腦尚未允許自動執行，任務已改為排隊。\n\n可在電腦接收頁勾選「允許手機任務自動執行」，或在 Claude Code 領取任務。");
                    else Toast.makeText(this,auto ? "已送出，電腦開始處理" : "已送出，任務排隊中",Toast.LENGTH_LONG).show();
                    refreshTasks();
                });
            } catch (Exception e) { main.post(() -> { submitTaskButton.setEnabled(true); submitTaskButton.setText("重試送出任務"); message(error(e)); }); }
        });
    }
    static String statusText(String status) {
        switch (status) {
            case "queued": return "排隊中"; case "running": return "執行中…"; case "done": return "✓ 完成";
            case "failed": return "✗ 失敗"; case "cancelled": return "已取消"; default: return status;
        }
    }
    void refreshTasks() {
        final Pairing target = connection;
        if (target == null || isDestroyed() || !tasksRefreshing.compareAndSet(false,true)) return;
        main.removeCallbacks(taskPoll);
        network.execute(() -> {
            try {
                JSONObject result = readJson(target,"/api/tasks?limit=10"); JSONArray items = result.getJSONArray("items");
                int active = result.optInt("active");
                main.post(() -> {
                    if (connection != target || isDestroyed()) return;
                    taskList.removeAllViews();
                    if (items.length() == 0) taskList.addView(text("\n還沒有任務。",13,MUTED,false));
                    for (int i=0;i<items.length();i++) {
                        JSONObject task = items.optJSONObject(i); if (task == null) continue;
                        String prompt = task.optString("prompt"); if (prompt.length() > 60) prompt = prompt.substring(0,60) + "…";
                        String mode = "auto".equals(task.optString("mode")) ? "自動" : "排隊";
                        String followUp = task.isNull("parent_id") ? "" : " · ↳ 補充";
                        TextView row = text(statusText(task.optString("status")) + " · " + mode + followUp + "\n" + prompt,13,GREEN,false);
                        row.setPadding(0,dp(14),0,0); row.setContentDescription("AI 任務，點選查看結果");
                        row.setOnClickListener(v -> showTask(target,task)); taskList.addView(row);
                    }
                    if (active > 0 && resumed) main.postDelayed(taskPoll,5000);
                });
            } catch (Exception ignored) {
                main.post(() -> { if (resumed) main.postDelayed(taskPoll,15000); });
            } finally { tasksRefreshing.set(false); }
        });
    }
    void showTask(Pairing target,JSONObject task) {
        final String id = task.optString("id"), status = task.optString("status");
        android.app.Dialog dialog = new android.app.Dialog(this);
        LinearLayout body = column(); body.setBackgroundColor(BG); body.setPadding(dp(20),dp(24),dp(20),dp(20));
        ScrollView scroll = new ScrollView(this); scroll.addView(body); scroll.setBackgroundColor(BG);
        body.addView(text("AI 任務 · " + statusText(status),18,GREEN,true));
        JSONArray names = task.optJSONArray("photo_names");
        int photoCount = names == null ? 0 : names.length();
        String photoText = photoCount == 0 ? "沒有照片" : (task.optBoolean("inherited_photos") ? "沿用上一個任務的 " + photoCount + " 張照片" : photoCount + " 張照片");
        String followUp = task.isNull("parent_id") ? "" : " · ↳ 補充任務";
        body.addView(text(("auto".equals(task.optString("mode")) ? "自動執行" : "排隊（Claude Code 領取）") + " · " + photoText + followUp,12,MUTED,false));
        space(body,10); body.addView(text("指示：\n" + task.optString("prompt"),14,GREEN,false));
        StringBuilder result = new StringBuilder();
        if (!task.isNull("reply") && !task.optString("reply").isEmpty()) result.append("AI 回覆：\n").append(task.optString("reply"));
        if (("failed".equals(status) || "cancelled".equals(status)) && !task.isNull("error")) result.append(result.length() > 0 ? "\n\n" : "").append("原因：").append(task.optString("error"));
        if (!task.isNull("screenshot_error")) result.append(result.length() > 0 ? "\n\n" : "").append(task.optString("screenshot_error"));
        if ("queued".equals(status)) result.append("等待電腦處理。");
        if ("running".equals(status)) result.append("電腦正在建模，完成後會顯示回覆與 Fusion 截圖。");
        space(body,10); body.addView(text(result.toString(),14,MUTED,false));
        ImageView shot = new ImageView(this); shot.setAdjustViewBounds(true); shot.setScaleType(ImageView.ScaleType.FIT_CENTER);
        LinearLayout.LayoutParams shotParams = new LinearLayout.LayoutParams(-1,-2); shotParams.topMargin = dp(12); body.addView(shot,shotParams);
        if ("queued".equals(status) || "running".equals(status)) {
            button("取消這個任務",false,body,v -> network.execute(() -> {
                try { sendJson(target,"POST","/api/tasks/" + id + "/cancel",null); main.post(() -> { if (isDestroyed()) return; dialog.dismiss(); refreshTasks(); }); }
                catch (Exception e) { main.post(() -> message(error(e))); }
            }));
        }
        button("補充／修改這個任務",true,body,v -> { dialog.dismiss(); setFollowUp(id,task.optString("prompt")); });
        button("關閉",false,body,v -> dialog.dismiss());
        dialog.setContentView(scroll); dialog.show(); dialog.getWindow().setLayout(-1,-1);
        if (task.optBoolean("has_screenshot")) {
            network.execute(() -> {
                try {
                    HttpURLConnection conn = open(target,"/api/tasks/" + id + "/screenshot"); Bitmap bitmap;
                    try { byte[] bytes = response(conn); bitmap = BitmapFactory.decodeByteArray(bytes,0,bytes.length); } finally { conn.disconnect(); }
                    main.post(() -> { if (!isDestroyed() && dialog.isShowing() && bitmap != null) shot.setImageBitmap(bitmap); });
                } catch (Exception ignored) {}
            });
        }
    }
    @Override protected void onResume() {
        super.onResume(); resumed = true;
        if (connection != null) refreshTasks();
    }
    @Override protected void onPause() {
        resumed = false; main.removeCallbacks(taskPoll); super.onPause();
    }
    @Override protected void onDestroy() {
        main.removeCallbacks(taskPoll); uploads.shutdown(); network.shutdown(); super.onDestroy();
    }
}
