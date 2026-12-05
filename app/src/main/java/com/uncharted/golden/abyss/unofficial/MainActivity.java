package com.uncharted.golden.abyss.unofficial;

import android.app.Activity;
import android.app.NativeActivity;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.graphics.Color;
import android.graphics.Typeface;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.os.Handler;
import android.os.Looper;
import android.provider.DocumentsContract;
import android.provider.Settings;
import android.text.InputType;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.HorizontalScrollView;
import android.widget.ImageView;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.ArrayAdapter;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.FileInputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;

/**
 * Launcher native untuk port Uncharted: Golden Abyss.
 *
 * Tampilan mengikuti desain uncharted.html (warna, tata letak, ikon) tetapi
 * dibangun dengan View Android asli - tanpa WebView. Semua fungsi lama
 * dipertahankan: pemilih folder aset (SAF), pemindaian aset, settings.ini,
 * navigasi gamepad, mulai game (NativeActivity) dan keluar.
 */
public class MainActivity extends Activity {

    private static final String REPO_URL =
            "https://github.com/WPsepta/Uncharted-Golden-Abyss-Port-Unofficial";
    private static final int REQ_PICK_ASSETS = 4217;
    private static final String DEFAULT_GAME_ELF_PATH =
            "/storage/emulated/0/Download/uncharted_decrypted.elf";

    private static final int GOLD = 0xFFE9A51E;
    private static final int GOLD_LIGHT = 0xFFFFDC79;
    private static final int WHITE = 0xFFF7F5EF;
    private static final int TEXT = 0xFFD0CFCA;
    private static final int TEXT_DIM = 0xFFC4C4BD;
    private static final int ROW_TEXT = 0xFFE4E1D8;

    private FrameLayout root;
    private LinearLayout menu;
    private ImageView titleImage;
    private LinearLayout githubChip;
    private TextView tvFolderStatus;
    private TextView tvVersion;
    private TextView tvToast;
    private FrameLayout aboutScreen;
    private FrameLayout settingsScreen;
    private LinearLayout tabBar;
    private LinearLayout panelHost;

    private final View[] menuItems = new View[5];
    private int selectedIndex = 0;
    private String activeTab = "Performa";
    private boolean fullscreen = false;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private Runnable toastHide;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        ensureStoragePermission();

        root = findViewById(R.id.root);
        menu = findViewById(R.id.menu);
        titleImage = findViewById(R.id.titleImage);
        githubChip = findViewById(R.id.githubChip);
        tvFolderStatus = findViewById(R.id.tvFolderStatus);
        tvVersion = findViewById(R.id.tvVersion);
        tvVersion.setText("versi " + appVersionName());
        tvToast = findViewById(R.id.tvToast);
        aboutScreen = findViewById(R.id.aboutScreen);
        settingsScreen = findViewById(R.id.settingsScreen);
        tabBar = findViewById(R.id.tabBar);
        panelHost = findViewById(R.id.panelHost);

        menuItems[0] = findViewById(R.id.btnStart);
        menuItems[1] = findViewById(R.id.btnFolder);
        menuItems[2] = findViewById(R.id.btnSettings);
        menuItems[3] = findViewById(R.id.btnAbout);
        menuItems[4] = findViewById(R.id.btnExit);

        menuItems[0].setOnClickListener(v -> { select(0); startGame(); });
        menuItems[1].setOnClickListener(v -> { select(1); openFolderPicker(); });
        menuItems[2].setOnClickListener(v -> { select(2); openSettings(); });
        menuItems[3].setOnClickListener(v -> { select(3); openAbout(); });
        menuItems[4].setOnClickListener(v -> { select(4); finish(); });
        githubChip.setOnClickListener(v -> {
            try {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(REPO_URL)));
            } catch (Exception e) {
                toast("Tidak bisa membuka browser");
            }
        });
        findViewById(R.id.closeAbout).setOnClickListener(v -> closeAbout());
        findViewById(R.id.closeSettings).setOnClickListener(v -> closeSettings());

        select(0);
        layoutPercentages();
        refreshFolderStatusText();
    }

    /** Posisi elemen mengikuti persentase desain HTML. */
    private void layoutPercentages() {
        root.post(() -> {
            int w = root.getWidth(), h = root.getHeight();
            if (w <= 0 || h <= 0) return;
            layoutAt(titleImage, w * 0.038f, h * 0.032f, (int) (w * 0.43f), ViewGroup.LayoutParams.WRAP_CONTENT);
            int menuW = Math.min((int) (w * 0.40f), dp(540));
            layoutAt(menu, w * 0.031f, h * 0.33f, menuW, ViewGroup.LayoutParams.WRAP_CONTENT);
            FrameLayout.LayoutParams fp = (FrameLayout.LayoutParams) tvFolderStatus.getLayoutParams();
            fp.gravity = Gravity.BOTTOM | Gravity.END;
            fp.setMargins(0, 0, dp(12), dp(12));
            tvFolderStatus.setLayoutParams(fp);
            FrameLayout.LayoutParams tp = (FrameLayout.LayoutParams) tvToast.getLayoutParams();
            tp.gravity = Gravity.BOTTOM | Gravity.CENTER_HORIZONTAL;
            tp.bottomMargin = (int) (h * 0.13f);
            tvToast.setLayoutParams(tp);
            tvToast.setMaxWidth((int) (w * 0.90f));
        });
    }

    private static void layoutAt(View v, float x, float y, int w, int h) {
        ViewGroup.LayoutParams lp = v.getLayoutParams();
        lp.width = w;
        if (h >= 0) lp.height = h;
        v.setLayoutParams(lp);
        v.setX(x);
        v.setY(y);
    }

    private String appVersionName() {
        try {
            return getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
        } catch (Exception e) {
            return "-";
        }
    }

    private void copyToClipboard(String label, CharSequence text) {
        ClipboardManager cm = (ClipboardManager) getSystemService(Context.CLIPBOARD_SERVICE);
        if (cm == null) {
            toast("Clipboard tidak tersedia");
            return;
        }
        cm.setPrimaryClip(ClipData.newPlainText(label, text));
        toast("Log disalin ke clipboard");
    }

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    // ------------------------------------------------------------------
    // Menu + gamepad
    // ------------------------------------------------------------------
    private void select(int index) {
        selectedIndex = index;
        for (int i = 0; i < menuItems.length; i++) {
            menuItems[i].setSelected(i == index);
        }
    }

    private void moveSelection(int delta) {
        int n = menuItems.length;
        select((selectedIndex + delta + n) % n);
    }

    private void activateSelected() {
        menuItems[selectedIndex].performClick();
    }

    @Override
    public boolean dispatchKeyEvent(KeyEvent event) {
        if (event.getAction() == KeyEvent.ACTION_DOWN) {
            switch (event.getKeyCode()) {
                case KeyEvent.KEYCODE_DPAD_UP:
                case KeyEvent.KEYCODE_DPAD_LEFT:
                    moveSelection(-1);
                    return true;
                case KeyEvent.KEYCODE_DPAD_DOWN:
                case KeyEvent.KEYCODE_DPAD_RIGHT:
                    moveSelection(1);
                    return true;
                case KeyEvent.KEYCODE_BUTTON_A:
                case KeyEvent.KEYCODE_DPAD_CENTER:
                case KeyEvent.KEYCODE_ENTER:
                    activateSelected();
                    return true;
                case KeyEvent.KEYCODE_BUTTON_B:
                    if (aboutScreen.getVisibility() == View.VISIBLE) { closeAbout(); return true; }
                    if (settingsScreen.getVisibility() == View.VISIBLE) { closeSettings(); return true; }
                    break;
                default:
                    break;
            }
        }
        return super.dispatchKeyEvent(event);
    }

    // ------------------------------------------------------------------
    // Toast
    // ------------------------------------------------------------------
    private void toast(String text) {
        tvToast.setText(text);
        tvToast.animate().cancel();
        tvToast.animate().alpha(1f).setDuration(180).start();
        if (toastHide != null) ui.removeCallbacks(toastHide);
        toastHide = () -> tvToast.animate().alpha(0f).setDuration(200).start();
        ui.postDelayed(toastHide, 2400);
    }

    // ------------------------------------------------------------------
    // Layar Tentang / Pengaturan
    // ------------------------------------------------------------------
    private void openAbout() {
        aboutScreen.setVisibility(View.VISIBLE);
        aboutScreen.requestFocus();
    }

    private void closeAbout() {
        aboutScreen.setVisibility(View.GONE);
    }

    private void openSettings() {
        settingsScreen.setVisibility(View.VISIBLE);
        buildTabs();
        showTab(activeTab);
    }

    private void closeSettings() {
        settingsScreen.setVisibility(View.GONE);
    }

    private void buildTabs() {
        tabBar.removeAllViews();
        for (String name : new String[]{"Performa", "Control", "System", "Info", "Cheat", "Log"}) {
            TextView tab = new TextView(this);
            tab.setText(name);
            tab.setTextSize(12);
            tab.setTextColor(Color.WHITE);
            tab.setGravity(Gravity.CENTER);
            tab.setSingleLine(true);
            tab.setEllipsize(android.text.TextUtils.TruncateAt.END);
            tab.setMinWidth(0);
            tab.setBackgroundResource(R.drawable.launcher_tab);
            int px = dp(6), py = dp(8);
            tab.setPadding(px, py, px, py);
            // Semua tab berbagi lebar sama -> baris penuh dari kiri sampai kanan
            // (di HTML: .settings-tab{flex:1 1 0}).
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                    0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
            lp.rightMargin = dp(4);
            tab.setLayoutParams(lp);
            tab.setOnClickListener(v -> showTab(name));
            tabBar.addView(tab);
        }
    }

    private void showTab(String name) {
        activeTab = name;
        for (int i = 0; i < tabBar.getChildCount(); i++) {
            TextView tab = (TextView) tabBar.getChildAt(i);
            tab.setSelected(tab.getText().toString().equals(name));
            tab.setTextColor(tab.getText().toString().equals(name) ? Color.WHITE : 0xFFDDDDDD);
        }
        panelHost.removeAllViews();
        switch (name) {
            case "Performa": buildPerformance(); break;
            case "Control": buildControl(); break;
            case "System": buildSystem(); break;
            case "Info": buildInfo(); break;
            case "Cheat": buildCheat(); break;
            case "Log": buildLog(); break;
            default: break;
        }
    }

    private TextView heading(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(WHITE);
        tv.setTextSize(20);
        tv.setTypeface(Typeface.DEFAULT_BOLD);
        tv.setPadding(0, dp(4), 0, dp(9));
        return tv;
    }

    private TextView note(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(0xFFC7C5BD);
        tv.setTextSize(13);
        tv.setLineSpacing(dp(3), 1f);
        tv.setPadding(0, dp(6), 0, dp(10));
        return tv;
    }

    private LinearLayout row(String title, String subtitle, View right) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        row.setBackgroundResource(R.drawable.launcher_row_bg);
        row.setPadding(dp(14), dp(11), dp(14), dp(11));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(7);
        row.setLayoutParams(lp);

        LinearLayout copy = new LinearLayout(this);
        copy.setOrientation(LinearLayout.VERTICAL);
        TextView t = new TextView(this);
        t.setText(title);
        t.setTextColor(ROW_TEXT);
        t.setTextSize(15);
        TextView st = new TextView(this);
        st.setText(subtitle);
        st.setTextColor(TEXT_DIM);
        st.setTextSize(12);
        copy.addView(t);
        copy.addView(st);
        row.addView(copy, new LinearLayout.LayoutParams(0,
                ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        if (right != null) row.addView(right);
        return row;
    }

    private TextView valueText(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextColor(WHITE);
        tv.setTextSize(14);
        tv.setTypeface(Typeface.DEFAULT_BOLD);
        return tv;
    }

    private CheckBox checkBox(boolean checked) {
        CheckBox cb = new CheckBox(this);
        cb.setChecked(checked);
        cb.setButtonTintList(ColorStateList.valueOf(GOLD));
        return cb;
    }

    private Spinner spinner(String[] values, int initial) {
        Spinner sp = new Spinner(this);
        ArrayAdapter<String> ad = new ArrayAdapter<>(this,
                android.R.layout.simple_spinner_dropdown_item, values);
        sp.setAdapter(ad);
        sp.setSelection(initial);
        sp.setBackgroundResource(R.drawable.launcher_input_bg);
        sp.setPadding(dp(10), dp(6), dp(10), dp(6));
        return sp;
    }

    private void buildPerformance() {
        panelHost.addView(heading("Performa"));
        panelHost.addView(row("Kualitas grafis", "Pilih kualitas tampilan antarmuka.",
                spinner(new String[]{"Rendah", "Standar", "Tinggi"}, 1)));
        panelHost.addView(row("Animasi antarmuka", "Aktifkan transisi dan efek visual.",
                checkBox(true)));
        panelHost.addView(note("Pengaturan ini mengatur tampilan antarmuka demo, "
                + "bukan performa emulator atau game."));
    }

    private void buildControl() {
        panelHost.addView(heading("Control"));
        panelHost.addView(row("Pilih", "Aksi utama pada menu.", valueText("Enter / Tap")));
        panelHost.addView(row("Kembali", "Menutup halaman pengaturan.", valueText("Esc / Tombol X")));
        panelHost.addView(row("Navigasi tab", "Pilih kategori pengaturan.", valueText("Tap tab")));
    }

    private void buildSystem() {
        panelHost.addView(heading("System"));
        Button toggle = new Button(this);
        toggle.setText("Aktifkan");
        toggle.setBackgroundResource(R.drawable.launcher_tab);
        toggle.setTextColor(Color.WHITE);
        TextView status = valueText(fullscreen ? "Layar penuh" : "Mode jendela");
        toggle.setOnClickListener(v -> {
            fullscreen = !fullscreen;
            setFullscreen(fullscreen);
            status.setText(fullscreen ? "Layar penuh" : "Mode jendela");
        });
        panelHost.addView(row("Layar penuh", "Sembunyikan antarmuka sistem.", toggle));
        panelHost.addView(row("Status layar", "Kondisi tampilan saat ini.", status));
        panelHost.addView(note("Mode layar penuh membutuhkan izin sistem dan harus "
                + "diaktifkan melalui tindakan pengguna."));
    }

    private void buildInfo() {
        panelHost.addView(heading("Info"));
        panelHost.addView(row("Nama aplikasi", "UNCHARTED: GOLDEN ABYSS", null));
        panelHost.addView(row("Antarmuka", "Android Native UI", null));
        panelHost.addView(row("Versi UI", "Settings build 2.0", null));
    }

    private void buildCheat() {
        panelHost.addView(heading("Cheat Uncharted: Golden Abyss"));
        String[][] cheats = {
                {"God Mode", "Immortal / tidak bisa mati"},
                {"Infinite Ammo", "Peluru tidak habis"},
                {"Infinite Health", "Darah tidak berkurang"},
                {"Infinite Money/Gold", "Uang tidak habis"},
                {"Unlock All Weapons", "Semua senjata terbuka"},
                {"Unlock All Treasures", "Semua harta karun terbuka"},
                {"Unlock All Chapters", "Semua chapter terbuka"},
                {"No Reload", "Tidak perlu reload"},
                {"One Hit Kill", "Satu pukul musuh mati"},
                {"Max Fire Rate", "Kecepatan tembak maksimal"},
        };
        for (String[] ch : cheats) {
            panelHost.addView(row(ch[0], ch[1], checkBox(false)));
        }
        panelHost.addView(note("Catatan: Cheat membutuhkan dukungan mesin rekompilasi "
                + "yang belum ada di build ini."));
    }

    private void buildLog() {
        panelHost.addView(heading("Log"));
        TextView tv = new TextView(this);
        tv.setText(readLog());
        tv.setTextSize(12);
        tv.setTypeface(Typeface.MONOSPACE);
        tv.setTextColor(0xFFDDDDDD);
        tv.setBackgroundResource(R.drawable.launcher_row_bg);
        tv.setPadding(dp(12), dp(10), dp(12), dp(10));
        panelHost.addView(tv);
        LinearLayout actions = new LinearLayout(this);
        actions.setOrientation(LinearLayout.HORIZONTAL);
        Button copy = new Button(this);
        copy.setText("Salin log");
        copy.setBackgroundResource(R.drawable.launcher_tab);
        copy.setTextColor(Color.WHITE);
        copy.setOnClickListener(v -> copyToClipboard("recomp.log", tv.getText()));
        Button refresh = new Button(this);
        refresh.setText("Muat ulang");
        refresh.setBackgroundResource(R.drawable.launcher_tab);
        refresh.setTextColor(Color.WHITE);
        refresh.setOnClickListener(v -> {
            tv.setText(readLog());
            toast("Log dimuat ulang");
        });
        LinearLayout.LayoutParams alp = new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        actions.addView(copy, alp);
        actions.addView(refresh, new LinearLayout.LayoutParams(
                0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f));
        panelHost.addView(actions);
    }

    private String readLog() {
        File f = logFile();
        if (!f.exists()) return "recomp.log belum ada.\nJalankan game minimal sekali.";
        try {
            byte[] buf = new byte[(int) Math.min(f.length(), 64 * 1024)];
            FileInputStream in = new FileInputStream(f);
            int total = 0, n;
            while (total < buf.length && (n = in.read(buf, total, buf.length - total)) > 0) {
                total += n;
            }
            in.close();
            return new String(buf, 0, total, StandardCharsets.UTF_8);
        } catch (java.io.IOException e) {
            return "Gagal membaca log: " + e.getMessage();
        }
    }

    private void setFullscreen(boolean on) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            WindowInsetsController ctl = getWindow().getInsetsController();
            if (ctl != null) {
                if (on) {
                    ctl.hide(WindowInsets.Type.systemBars());
                    ctl.setSystemBarsBehavior(
                            WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
                } else {
                    ctl.show(WindowInsets.Type.systemBars());
                }
            }
        } else {
            int flags = on
                    ? View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                      | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    : 0;
            getWindow().getDecorView().setSystemUiVisibility(flags);
        }
    }

    // ------------------------------------------------------------------
    // Izin storage
    // ------------------------------------------------------------------
    private void ensureStoragePermission() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            if (!Environment.isExternalStorageManager()) {
                try {
                    startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
                } catch (Exception e) {
                    android.util.Log.e("Launcher", "cannot open storage settings", e);
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Pemilih folder aset
    // ------------------------------------------------------------------
    private void openFolderPicker() {
        Intent i = new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE);
        i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION
                | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
        startActivityForResult(i, REQ_PICK_ASSETS);
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_PICK_ASSETS || resultCode != RESULT_OK || data == null) return;
        Uri uri = data.getData();
        if (uri == null) return;
        try {
            getContentResolver().takePersistableUriPermission(
                    uri, Intent.FLAG_GRANT_READ_URI_PERMISSION);
        } catch (SecurityException e) {
            android.util.Log.e("Launcher", "persistable uri permission denied", e);
        }
        String path = derivePrimaryPath(uri);
        if (path == null || path.trim().isEmpty()) {
            toast("Folder tidak bisa dipetakan ke path file. Pilih folder di storage internal.");
            return;
        }
        getSharedPreferences("launcher", MODE_PRIVATE).edit()
                .putString("asset_uri", uri.toString())
                .putString("asset_dir", path)
                .apply();
        writeSettings();
        refreshFolderStatusText();
        startFolderScan(path);
        toast("Folder aset dipilih");
    }

    private static String derivePrimaryPath(Uri uri) {
        String docId;
        try {
            docId = DocumentsContract.getTreeDocumentId(uri);
        } catch (Exception e) {
            try {
                docId = DocumentsContract.getDocumentId(uri);
            } catch (Exception e2) {
                return null;
            }
        }
        if (docId == null) return null;
        int i = docId.indexOf(':');
        if (i < 0) return null;
        String vol = docId.substring(0, i);
        String rel = docId.substring(i + 1);
        if (rel.isEmpty()) return null;
        if ("primary".equalsIgnoreCase(vol)) return "/storage/emulated/0/" + rel;
        return "/storage/" + vol + "/" + rel;
    }

    private boolean assetSelected() {
        String dir = getSharedPreferences("launcher", MODE_PRIVATE).getString("asset_dir", "");
        return dir != null && !dir.trim().isEmpty();
    }

    private String assetDirForIni() {
        return getSharedPreferences("launcher", MODE_PRIVATE).getString("asset_dir", "");
    }

    private String assetUriForIni() {
        return getSharedPreferences("launcher", MODE_PRIVATE).getString("asset_uri", "");
    }

    /** Tampilkan ringkasan folder terpilih (pengganti #folderStatus di HTML). */
    private void refreshFolderStatusText() {
        String dir = assetDirForIni();
        if (dir == null || dir.trim().isEmpty()) {
            tvFolderStatus.setVisibility(View.GONE);
            return;
        }
        String json = getSharedPreferences("launcher", MODE_PRIVATE)
                .getString("folder_status", "{}");
        tvFolderStatus.setText("📁 " + new File(dir).getName() + "\n" + summaryFromJson(json));
        tvFolderStatus.setVisibility(View.VISIBLE);
    }

    private static String summaryFromJson(String json) {
        try {
            org.json.JSONObject o = new org.json.JSONObject(json);
            return "Total: " + o.optInt("total") + "  ·  .bstex: " + o.optInt("btex")
                    + "\n.bsm: " + o.optInt("bsm") + "  ·  .png: " + o.optInt("png");
        } catch (Exception e) {
            return "Total: -";
        }
    }

    // ------------------------------------------------------------------
    // Scan folder aset (worker thread)
    // ------------------------------------------------------------------
    private void startFolderScan(final String path) {
        if (path == null || path.trim().isEmpty()) return;
        new Thread(() -> {
            long[] c = new long[13];
            try {
                walk(new File(path), c, 0);
            } catch (Throwable ignored) {
            }
            String json = buildFolderStatusJson(path, c);
            getSharedPreferences("launcher", MODE_PRIVATE).edit()
                    .putString("folder_status", json).apply();
            runOnUiThread(() -> {
                refreshFolderStatusText();
                if (activeTab.equals("Log") && settingsScreen.getVisibility() == View.VISIBLE) {
                    // biarkan log apa adanya
                }
            });
        }, "folder-scan").start();
    }

    private static void walk(File dir, long[] c, int depth) {
        if (depth > 12) return;
        File[] fs = dir.listFiles();
        if (fs == null) return;
        for (File f : fs) {
            if (f.isDirectory()) {
                walk(f, c, depth + 1);
            } else if (f.isFile()) {
                c[0]++;
                String name = f.getName().toLowerCase();
                int dot = name.lastIndexOf('.');
                String ext = (dot >= 0) ? name.substring(dot) : "";
                switch (ext) {
                    case ".bstex": c[1]++; break;
                    case ".bsm": c[2]++; break;
                    case ".bsanim": case ".bssceneanim": c[3]++; break;
                    case ".xvag": c[4]++; break;
                    case ".hkx": c[5]++; break;
                    case ".bsp": c[6]++; break;
                    case ".bnk": c[7]++; break;
                    case ".bsfnt": c[8]++; break;
                    case ".png": c[9]++; break;
                    case ".csv": c[10]++; break;
                    case ".dll": c[11]++; break;
                    default: c[12]++; break;
                }
            }
        }
    }

    private String buildFolderStatusJson(String path, long[] c) {
        String folderName = path;
        try {
            folderName = new File(path).getName();
            if (folderName.isEmpty()) folderName = path;
        } catch (Throwable ignored) {
        }
        return "{\"folder\":\"" + escapeJson(folderName) + "\","
                + "\"total\":" + c[0] + ",\"btex\":" + c[1] + ",\"bsm\":" + c[2]
                + ",\"bsanim\":" + c[3] + ",\"xvag\":" + c[4] + ",\"hkx\":" + c[5]
                + ",\"bsp\":" + c[6] + ",\"bnk\":" + c[7] + ",\"bsfnt\":" + c[8]
                + ",\"png\":" + c[9] + ",\"csv\":" + c[10] + ",\"dll\":" + c[11]
                + ",\"other\":" + c[12] + "}";
    }

    private static String escapeJson(String s) {
        if (s == null) return "";
        return s.replace("\\", "\\\\").replace("\"", "\\\"");
    }

    // ------------------------------------------------------------------
    // Mulai game
    // ------------------------------------------------------------------
    private void startGame() {
        if (!assetSelected()) {
            toast("File game belum dipilih. Silakan pilih folder aset.");
            openFolderPicker();
            return;
        }
        writeSettings();
        try {
            Intent i = new Intent(this, NativeActivity.class);
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
            startActivity(i);
        } catch (Exception e) {
            toast("Gagal memulai game: " + e.getMessage());
        }
    }

    // ------------------------------------------------------------------
    // settings.ini untuk sisi native
    // ------------------------------------------------------------------
    private File settingsFile() {
        return new File(getFilesDir(), "settings.ini");
    }

    private File logFile() {
        return new File(getFilesDir(), "recomp.log");
    }

    private void writeSettings() {
        SharedPreferences p = getSharedPreferences("launcher", MODE_PRIVATE);
        int fps = p.getInt("fps", 30);
        int preset = p.getInt("touch_preset", 0);
        int sensitivity = p.getInt("sensitivity", 50);
        boolean showFps = p.getBoolean("show_fps", false);
        boolean vsync = p.getBoolean("vsync", true);
        String ini = "fps=" + fps + "\n"
                + "touch_preset=" + preset + "\n"
                + "sensitivity=" + sensitivity + "\n"
                + "show_fps=" + (showFps ? 1 : 0) + "\n"
                + "vsync=" + (vsync ? 1 : 0) + "\n"
                + "asset_dir=" + assetDirForIni() + "\n"
                + "asset_uri=" + assetUriForIni() + "\n"
                + "use_game_elf=" + (p.getBoolean("use_game_elf", true) ? 1 : 0) + "\n"
                + "game_elf_path=" + p.getString("game_elf_path", DEFAULT_GAME_ELF_PATH) + "\n";
        try {
            java.io.FileOutputStream out = new java.io.FileOutputStream(settingsFile());
            out.write(ini.getBytes(StandardCharsets.UTF_8));
            out.close();
        } catch (java.io.IOException e) {
            android.util.Log.e("Launcher", "cannot write settings.ini", e);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        refreshFolderStatusText();
        String dir = assetDirForIni();
        if (dir != null && !dir.trim().isEmpty()) {
            startFolderScan(dir);
        }
    }
}
