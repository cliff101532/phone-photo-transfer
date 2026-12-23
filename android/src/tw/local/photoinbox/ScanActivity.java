package tw.local.photoinbox;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.ImageFormat;
import android.graphics.Matrix;
import android.graphics.SurfaceTexture;
import android.hardware.camera2.*;
import android.hardware.camera2.params.StreamConfigurationMap;
import android.media.Image;
import android.media.ImageReader;
import android.os.Bundle;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.SystemClock;
import android.util.Size;
import android.view.*;
import android.widget.*;
import com.google.zxing.BinaryBitmap;
import com.google.zxing.PlanarYUVLuminanceSource;
import com.google.zxing.common.HybridBinarizer;
import com.google.zxing.qrcode.QRCodeReader;
import java.nio.ByteBuffer;
import java.util.Arrays;

/** On-device QR decoding. No Google account, cloud scanning, or Play Services needed. */
public class ScanActivity extends Activity implements TextureView.SurfaceTextureListener {
    TextureView preview;
    TextView hint;
    HandlerThread thread;
    Handler worker;
    CameraDevice camera;
    CameraCaptureSession session;
    ImageReader images;
    volatile boolean active, found;
    boolean opening;
    long lastFrame;
    int sensorOrientation=90;
    Size size=new Size(640,480);
    final QRCodeReader decoder=new QRCodeReader();

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        FrameLayout frame=new FrameLayout(this); frame.setBackgroundColor(Color.BLACK);
        preview=new TextureView(this); preview.setSurfaceTextureListener(this); frame.addView(preview,new FrameLayout.LayoutParams(-1,-1));
        LinearLayout overlay=new LinearLayout(this); overlay.setOrientation(LinearLayout.VERTICAL); overlay.setPadding(28,28,28,28); overlay.setBackgroundColor(0xcc234e3f);
        hint=new TextView(this); hint.setText("對準電腦上的 QR Code\n辨識成功後會自動配對"); hint.setTextColor(Color.WHITE); hint.setTextSize(18); overlay.addView(hint);
        Button cancel=new Button(this); cancel.setText("取消掃描"); cancel.setOnClickListener(v -> finish()); overlay.addView(cancel);
        FrameLayout.LayoutParams overlayParams=new FrameLayout.LayoutParams(-1,-2,Gravity.BOTTOM); frame.addView(overlay,overlayParams);
        frame.setOnApplyWindowInsetsListener((view,insets) -> { view.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom()); return insets; });
        setContentView(frame); getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }
    @Override protected void onResume() {
        super.onResume(); active=true; thread=new HandlerThread("qr-camera"); thread.start(); worker=new Handler(thread.getLooper());
        if (preview.isAvailable()) open();
    }
    @Override protected void onPause() {
        active=false;
        if (session!=null) { session.close(); session=null; }
        if (camera!=null) { camera.close(); camera=null; }
        if (images!=null) { images.close(); images=null; }
        if (thread!=null) thread.quitSafely(); opening=false;
        super.onPause();
    }
    void fail() { runOnUiThread(() -> hint.setText("相機無法啟動。請返回並使用「貼上並連線」，或稍後重試。")); }
    void open() {
        if (!active || opening || camera!=null || checkSelfPermission(Manifest.permission.CAMERA)!=PackageManager.PERMISSION_GRANTED) return;
        opening=true;
        try {
            CameraManager manager=(CameraManager)getSystemService(CAMERA_SERVICE);
            String selected=null; CameraCharacteristics details=null;
            for (String id:manager.getCameraIdList()) {
                CameraCharacteristics c=manager.getCameraCharacteristics(id);
                if (selected==null || Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK).equals(c.get(CameraCharacteristics.LENS_FACING))) { selected=id; details=c; }
                if (Integer.valueOf(CameraCharacteristics.LENS_FACING_BACK).equals(c.get(CameraCharacteristics.LENS_FACING))) break;
            }
            if (selected==null || details==null) { fail(); return; }
            Integer orientation=details.get(CameraCharacteristics.SENSOR_ORIENTATION); if (orientation!=null) sensorOrientation=orientation;
            StreamConfigurationMap map=details.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP);
            Size[] available=map.getOutputSizes(ImageFormat.YUV_420_888);
            Size[] previews=map.getOutputSizes(SurfaceTexture.class);
            long best=Long.MAX_VALUE;
            for (Size candidate:available) {
                if (!Arrays.asList(previews).contains(candidate)) continue;
                long score=Math.abs((long)candidate.getWidth()*candidate.getHeight()-640*480);
                if (score<best) { best=score; size=candidate; }
            }
            if (best==Long.MAX_VALUE) { fail(); return; }
            images=ImageReader.newInstance(size.getWidth(),size.getHeight(),ImageFormat.YUV_420_888,2);
            images.setOnImageAvailableListener(reader -> decode(reader),worker);
            manager.openCamera(selected,new CameraDevice.StateCallback() {
                @Override public void onOpened(CameraDevice device) { if (!active) { device.close(); return; } camera=device; opening=false; startPreview(); }
                @Override public void onDisconnected(CameraDevice device) { device.close(); camera=null; fail(); }
                @Override public void onError(CameraDevice device,int error) { device.close(); camera=null; opening=false; fail(); }
            },worker);
        } catch (Exception e) { opening=false; fail(); }
    }
    void transform() {
        int width=preview.getWidth(),height=preview.getHeight();
        if (width == 0 || height == 0) return;
        Matrix matrix=new Matrix();
        // TextureView already applies SENSOR_ORIENTATION. Do not rotate it twice.
        // https://developer.android.com/media/camera/camera2/camera-preview
        int displayDegrees = getWindowManager().getDefaultDisplay().getRotation() * 90;
        float orientedWidth = sensorOrientation % 180 == 90 ? size.getHeight() : size.getWidth();
        float orientedHeight = sensorOrientation % 180 == 90 ? size.getWidth() : size.getHeight();
        float rotatedWidth = displayDegrees % 180 == 90 ? orientedHeight : orientedWidth;
        float rotatedHeight = displayDegrees % 180 == 90 ? orientedWidth : orientedHeight;
        float fill = Math.max(width / rotatedWidth, height / rotatedHeight);
        // Undo TextureView's default stretching, compensate display rotation,
        // then uniformly fill the viewport (center crop, no distortion).
        matrix.setScale(orientedWidth / width, orientedHeight / height, width / 2f, height / 2f);
        matrix.postRotate(-displayDegrees, width / 2f, height / 2f);
        matrix.postScale(fill, fill, width / 2f, height / 2f);
        preview.setTransform(matrix);
    }
    void startPreview() {
        try {
            SurfaceTexture texture=preview.getSurfaceTexture(); if (texture==null || images==null) return;
            texture.setDefaultBufferSize(size.getWidth(),size.getHeight()); Surface surface=new Surface(texture);
            runOnUiThread(() -> transform());
            CaptureRequest.Builder request=camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW);
            request.addTarget(surface); request.addTarget(images.getSurface());
            request.set(CaptureRequest.CONTROL_AF_MODE,CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE);
            camera.createCaptureSession(Arrays.asList(surface,images.getSurface()),new CameraCaptureSession.StateCallback() {
                @Override public void onConfigured(CameraCaptureSession ready) {
                    if (!active || camera==null) { ready.close(); surface.release(); return; }
                    session=ready;
                    try { ready.setRepeatingRequest(request.build(),null,worker); } catch (Exception e) { fail(); }
                }
                @Override public void onConfigureFailed(CameraCaptureSession ready) { surface.release(); fail(); }
                @Override public void onClosed(CameraCaptureSession closed) { surface.release(); }
            },worker);
        } catch (Exception e) { fail(); }
    }
    void decode(ImageReader reader) {
        Image image=null;
        try {
            image=reader.acquireLatestImage();
            if (image==null || found || !active || SystemClock.elapsedRealtime()-lastFrame<200) return;
            lastFrame=SystemClock.elapsedRealtime();
            int width=image.getWidth(),height=image.getHeight(); Image.Plane plane=image.getPlanes()[0]; ByteBuffer buffer=plane.getBuffer();
            byte[] luma=new byte[width*height]; int rowStride=plane.getRowStride(),pixelStride=plane.getPixelStride(),offset=buffer.position();
            for (int row=0;row<height;row++) for (int col=0;col<width;col++) luma[row*width+col]=buffer.get(offset+row*rowStride+col*pixelStride);
            String value=decoder.decode(new BinaryBitmap(new HybridBinarizer(new PlanarYUVLuminanceSource(luma,width,height,0,0,width,height,false)))).getText();
            try { Pairing.parse(value); } catch (IllegalArgumentException invalid) { runOnUiThread(() -> hint.setText("這不是隨拍傳配對碼，請掃描電腦接收頁的 QR Code。")); return; }
            found=true;
            runOnUiThread(() -> { setResult(RESULT_OK,new Intent().putExtra("pairing",value)); finish(); });
        } catch (Exception ignored) {
            // Most preview frames contain no readable QR code.
        } finally { decoder.reset(); if (image!=null) image.close(); }
    }
    @Override public void onSurfaceTextureAvailable(SurfaceTexture texture,int width,int height) { open(); }
    @Override public void onSurfaceTextureSizeChanged(SurfaceTexture texture,int width,int height) { transform(); }
    @Override public boolean onSurfaceTextureDestroyed(SurfaceTexture texture) { return true; }
    @Override public void onSurfaceTextureUpdated(SurfaceTexture texture) {}
}
