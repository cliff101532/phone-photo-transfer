package tw.local.photoinbox;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.os.IBinder;
import android.os.PowerManager;

public final class UploadService extends Service {
    private static final String CHANNEL = "uploads";
    private static UploadService running;
    private PowerManager.WakeLock wakeLock;

    static void stopIfIdle() {
        if (running != null && !MainActivity.hasActiveUploads()) running.stopSelf();
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        NotificationManager manager = getSystemService(NotificationManager.class);
        manager.createNotificationChannel(new NotificationChannel(
            CHANNEL, "檔案傳送", NotificationManager.IMPORTANCE_LOW));
        Intent launch = new Intent(this, MainActivity.class)
            .addFlags(Intent.FLAG_ACTIVITY_CLEAR_TOP | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent open = PendingIntent.getActivity(this, 0, launch, PendingIntent.FLAG_IMMUTABLE);
        startForeground(1, new Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.stat_sys_upload)
            .setContentTitle("隨拍傳")
            .setContentText("正在傳送檔案到電腦")
            .setContentIntent(open)
            .setOngoing(true)
            .build());
        running = this;
        if (!MainActivity.hasActiveUploads()) {
            stopSelf(startId);
            return START_NOT_STICKY;
        }
        if (wakeLock == null) {
            wakeLock = getSystemService(PowerManager.class)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "PhotoInbox:Upload");
            wakeLock.acquire(6L * 60 * 60 * 1000);
        }
        return START_NOT_STICKY;
    }

    @Override public void onTimeout(int startId, int fgsType) {
        stopSelf(startId);
    }

    @Override public IBinder onBind(Intent intent) {
        return null;
    }

    @Override public void onDestroy() {
        if (running == this) running = null;
        if (wakeLock != null && wakeLock.isHeld()) wakeLock.release();
        super.onDestroy();
    }
}
