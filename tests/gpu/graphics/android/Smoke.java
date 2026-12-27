// Copyright (c) 2026 Gavin
// SPDX-License-Identifier: FSPL-1.0
package org.ficshscript.gfx;

import android.app.Activity;
import android.graphics.Bitmap;
import android.graphics.Color;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.PixelCopy;
import android.util.Log;
import android.view.Surface;
import android.view.SurfaceHolder;
import android.view.SurfaceView;

public final class Smoke extends Activity implements SurfaceHolder.Callback {
    static { System.loadLibrary("gfx"); }
    private static native int test(Surface surface);
    private static native int ready();
    private static native void copied();
    private final Handler handler = new Handler(Looper.getMainLooper());
    private Thread worker;
    private int pixelStatus = 14;

    public void onCreate(Bundle state) {
        super.onCreate(state);
        SurfaceView view = new SurfaceView(this);
        view.getHolder().addCallback(this);
        setContentView(view);
    }

    public void surfaceCreated(SurfaceHolder holder) {
        Surface surface = holder.getSurface();
        worker = new Thread(() -> {
            int result = test(surface);
            handler.post(() -> {
                if (isDestroyed()) return;
                Log.i("FicshGfx", "result=" + (result == 0 ? pixelStatus : result));
                finish();
            });
        });
        worker.start();
        handler.postDelayed(() -> copy(surface), 100);
    }

    private void copy(Surface surface) {
        if (!surface.isValid() || worker == null || !worker.isAlive()) return;
        if (ready() == 0) {
            handler.postDelayed(() -> copy(surface), 16);
            return;
        }
        Bitmap pixel = Bitmap.createBitmap(1, 1, Bitmap.Config.ARGB_8888);
        PixelCopy.request(surface, pixel, status -> {
            if (status == PixelCopy.ERROR_SOURCE_NO_DATA) {
                handler.postDelayed(() -> copy(surface), 16);
                return;
            }
            int c = pixel.getPixel(0, 0);
            if (status == PixelCopy.SUCCESS && Color.green(c) > 170
                    && Color.blue(c) > 110 && Color.red(c) < 90) pixelStatus = 0;
            Log.i("FicshGfx", "pixel=" + Integer.toHexString(c) + " copy=" + status);
            copied();
        }, handler);
    }

    public void surfaceChanged(SurfaceHolder holder, int format, int width, int height) {}
    public void surfaceDestroyed(SurfaceHolder holder) {
        handler.removeCallbacksAndMessages(null);
        copied();
        try { if (worker != null) worker.join(); }
        catch (InterruptedException e) { Thread.currentThread().interrupt(); }
        worker = null;
    }
}
