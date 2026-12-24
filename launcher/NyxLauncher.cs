using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;

namespace NyxLauncher
{
    internal static class NativeCreds
    {
        private const int CRED_TYPE_GENERIC = 1;
        private const int CRED_PERSIST_LOCAL_MACHINE = 2;

        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        private struct CREDENTIAL
        {
            public uint Flags;
            public uint Type;
            public string TargetName;
            public string Comment;
            public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
            public uint CredentialBlobSize;
            public IntPtr CredentialBlob;
            public uint Persist;
            public uint AttributeCount;
            public IntPtr Attributes;
            public string TargetAlias;
            public string UserName;
        }

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CredWriteW([In] ref CREDENTIAL userCredential, [In] uint flags);

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CredReadW(string target, uint type, uint reservedFlag, out IntPtr credentialPtr);

        [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool CredDeleteW(string target, uint type, uint flags);

        [DllImport("advapi32.dll", SetLastError = true)]
        private static extern void CredFree([In] IntPtr cred);

        public const string TargetName = "NYX-Polybrain:AccessCode";

        public static string Read()
        {
            IntPtr ptr;
            if (!CredReadW(TargetName, CRED_TYPE_GENERIC, 0, out ptr))
                return null;
            try
            {
                CREDENTIAL cred = (CREDENTIAL)Marshal.PtrToStructure(ptr, typeof(CREDENTIAL));
                if (cred.CredentialBlob == IntPtr.Zero || cred.CredentialBlobSize == 0)
                    return null;
                byte[] blob = new byte[cred.CredentialBlobSize];
                Marshal.Copy(cred.CredentialBlob, blob, 0, blob.Length);
                return Encoding.UTF8.GetString(blob);
            }
            finally
            {
                CredFree(ptr);
            }
        }

        public static bool Write(string secret)
        {
            byte[] blob = Encoding.UTF8.GetBytes(secret);
            IntPtr blobPtr = Marshal.AllocCoTaskMem(blob.Length);
            try
            {
                Marshal.Copy(blob, 0, blobPtr, blob.Length);
                CREDENTIAL cred = new CREDENTIAL();
                cred.Type = CRED_TYPE_GENERIC;
                cred.TargetName = TargetName;
                cred.Comment = "NYX Polybrain desktop launcher access code";
                cred.CredentialBlobSize = (uint)blob.Length;
                cred.CredentialBlob = blobPtr;
                cred.Persist = CRED_PERSIST_LOCAL_MACHINE;
                cred.UserName = Environment.UserName;
                return CredWriteW(ref cred, 0);
            }
            finally
            {
                // Zero native buffer before freeing.
                byte[] zeros = new byte[blob.Length];
                Marshal.Copy(zeros, 0, blobPtr, zeros.Length);
                Marshal.FreeCoTaskMem(blobPtr);
            }
        }

        public static bool Delete()
        {
            return CredDeleteW(TargetName, CRED_TYPE_GENERIC, 0);
        }

        public static string GenerateStrongCode()
        {
            byte[] raw = new byte[24];
            using (RNGCryptoServiceProvider rng = new RNGCryptoServiceProvider())
            {
                rng.GetBytes(raw);
            }
            return Convert.ToBase64String(raw).Replace('+', '-').Replace('/', '_').TrimEnd('=');
        }
    }

    internal class LauncherConfig
    {
        public string profile { get; set; }
        public string repoRoot { get; set; }
    }

    internal class InstanceState
    {
        public int pid { get; set; }
        public int port { get; set; }
        public string profile { get; set; }
        public string origin { get; set; }
        public string startedAt { get; set; }
    }

    internal static class AppPaths
    {
        public static string DataDir
        {
            get
            {
                string dir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "NYX");
                Directory.CreateDirectory(dir);
                return dir;
            }
        }
        public static string ConfigFile { get { return Path.Combine(DataDir, "launcher.json"); } }
        public static string InstanceFile { get { return Path.Combine(DataDir, "instance.json"); } }
        public static string LogDir
        {
            get
            {
                string dir = Path.Combine(DataDir, "logs");
                Directory.CreateDirectory(dir);
                return dir;
            }
        }
        public static string LogFile { get { return Path.Combine(LogDir, "backend.log"); } }
        public static string WindowProfileDir
        {
            get
            {
                string dir = Path.Combine(DataDir, "window-profile");
                Directory.CreateDirectory(dir);
                return dir;
            }
        }
    }

    internal static class JsonHelper
    {
        private static readonly JavaScriptSerializer Ser = new JavaScriptSerializer();

        public static T Read<T>(string path) where T : class
        {
            try
            {
                if (!File.Exists(path)) return null;
                return Ser.Deserialize<T>(File.ReadAllText(path, Encoding.UTF8));
            }
            catch
            {
                return null;
            }
        }

        public static void Write(string path, object obj)
        {
            string tmp = path + ".tmp";
            File.WriteAllText(tmp, Ser.Serialize(obj), Encoding.UTF8);
            if (File.Exists(path)) File.Delete(path);
            File.Move(tmp, path);
        }

        public static string Serialize(object obj)
        {
            return Ser.Serialize(obj);
        }

        public static Dictionary<string, object> ParseDict(string json)
        {
            return Ser.Deserialize<Dictionary<string, object>>(json);
        }
    }

    internal static class BackendClient
    {
        public static bool ProbeHealth(string origin, out bool desktopEnabled)
        {
            desktopEnabled = false;
            try
            {
                HttpWebRequest req = (HttpWebRequest)WebRequest.Create(origin + "/healthz");
                req.Method = "GET";
                req.Proxy = null;
                req.Timeout = 1500;
                req.ReadWriteTimeout = 1500;
                req.Host = new Uri(origin).Authority;
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                    if (resp.StatusCode != HttpStatusCode.OK) return false;
                    using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                    {
                        Dictionary<string, object> data = JsonHelper.ParseDict(sr.ReadToEnd());
                        if (data != null && data.ContainsKey("service") && Convert.ToString(data["service"]) == "nyx")
                        {
                            desktopEnabled = data.ContainsKey("desktop") && Convert.ToBoolean(data["desktop"]);
                            return true;
                        }
                    }
                }
            }
            catch
            {
                return false;
            }
            return false;
        }

        public static string RequestHandoffTicket(string origin, string accessCode, out int statusCode)
        {
            statusCode = 0;
            byte[] payload = Encoding.UTF8.GetBytes(JsonHelper.Serialize(new Dictionary<string, string> { { "code", accessCode } }));
            HttpWebRequest req = (HttpWebRequest)WebRequest.Create(origin + "/v1/desktop/handoff");
            req.Method = "POST";
            req.Proxy = null;
            req.Timeout = 5000;
            req.ReadWriteTimeout = 5000;
            req.ContentType = "application/json";
            req.ContentLength = payload.Length;
            req.Host = new Uri(origin).Authority;
            req.Headers.Add("Origin", origin);

            try
            {
                using (Stream st = req.GetRequestStream())
                {
                    st.Write(payload, 0, payload.Length);
                }
                using (HttpWebResponse resp = (HttpWebResponse)req.GetResponse())
                {
                    statusCode = (int)resp.StatusCode;
                    using (StreamReader sr = new StreamReader(resp.GetResponseStream(), Encoding.UTF8))
                    {
                        Dictionary<string, object> data = JsonHelper.ParseDict(sr.ReadToEnd());
                        if (data != null && data.ContainsKey("ticket"))
                            return Convert.ToString(data["ticket"]);
                    }
                }
            }
            catch (WebException ex)
            {
                HttpWebResponse errResp = ex.Response as HttpWebResponse;
                if (errResp != null)
                {
                    statusCode = (int)errResp.StatusCode;
                    errResp.Close();
                }
            }
            return null;
        }

        public static string FindAppBrowser()
        {
            string[] candidates = new string[]
            {
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Microsoft\Edge\Application\msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Microsoft\Edge\Application\msedge.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles), @"Google\Chrome\Application\chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86), @"Google\Chrome\Application\chrome.exe"),
                Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), @"Google\Chrome\Application\chrome.exe")
            };
            foreach (string path in candidates)
            {
                if (File.Exists(path)) return path;
            }
            return null;
        }

        public static void OpenHudWindow(string origin, string ticket)
        {
            string url = origin + "/hud";
            if (!string.IsNullOrEmpty(ticket))
            {
                url += "#ticket=" + ticket;
            }
            string browser = FindAppBrowser();
            if (browser != null)
            {
                string args = string.Format(
                    "--app=\"{0}\" --user-data-dir=\"{1}\" --window-size=1440,900 --no-first-run --no-default-browser-check",
                    url,
                    AppPaths.WindowProfileDir
                );
                ProcessStartInfo psi = new ProcessStartInfo(browser, args);
                psi.UseShellExecute = false;
                Process.Start(psi);
            }
            else
            {
                Process.Start(url);
            }
        }
    }

    internal sealed class CredentialsDialog : Form
    {
        private readonly TextBox _codeBox;
        private readonly CheckBox _showBox;
        private readonly CheckBox _rememberBox;
        private readonly ComboBox _profileBox;
        private readonly bool _hasExisting;

        public string AccessCode { get { return _codeBox.Text.Trim(); } }
        public bool Remember { get { return _rememberBox.Checked; } }
        public string SelectedProfile { get { return _profileBox.SelectedIndex == 1 ? "live" : "demo"; } }
        public bool Cleared { get; private set; }

        public CredentialsDialog(string title, string subtitle, string initialProfile, bool hasExisting, string primaryLabel, Icon appIcon)
        {
            _hasExisting = hasExisting;
            Text = title;
            Icon = appIcon;
            StartPosition = FormStartPosition.CenterScreen;
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = false;
            MinimizeBox = false;
            ClientSize = new Size(440, hasExisting ? 316 : 292);
            BackColor = Color.FromArgb(10, 4, 6);
            ForeColor = Color.FromArgb(244, 236, 239);
            Font = new Font("Segoe UI", 9.5f);

            Label heading = new Label();
            heading.Text = title;
            heading.Font = new Font("Segoe UI", 14f, FontStyle.Bold);
            heading.ForeColor = Color.FromArgb(255, 244, 240);
            heading.SetBounds(24, 18, 392, 28);
            Controls.Add(heading);

            Label desc = new Label();
            desc.Text = subtitle;
            desc.ForeColor = Color.FromArgb(196, 168, 174);
            desc.SetBounds(24, 48, 392, 40);
            Controls.Add(desc);

            Label codeLabel = new Label();
            codeLabel.Text = "Personal access code";
            codeLabel.SetBounds(24, 96, 220, 20);
            Controls.Add(codeLabel);

            Button genBtn = new Button();
            genBtn.Text = "Generate";
            genBtn.FlatStyle = FlatStyle.Flat;
            genBtn.FlatAppearance.BorderColor = Color.FromArgb(90, 38, 46);
            genBtn.BackColor = Color.FromArgb(26, 10, 14);
            genBtn.ForeColor = Color.FromArgb(240, 72, 86);
            genBtn.SetBounds(326, 92, 90, 26);
            genBtn.Click += delegate
            {
                _codeBox.Text = NativeCreds.GenerateStrongCode();
                _showBox.Checked = true;
            };
            Controls.Add(genBtn);

            _codeBox = new TextBox();
            _codeBox.UseSystemPasswordChar = true;
            _codeBox.BackColor = Color.FromArgb(22, 10, 13);
            _codeBox.ForeColor = Color.FromArgb(248, 240, 242);
            _codeBox.BorderStyle = BorderStyle.FixedSingle;
            _codeBox.Font = new Font("Consolas", 10.5f);
            _codeBox.SetBounds(24, 122, 392, 28);
            Controls.Add(_codeBox);

            _showBox = new CheckBox();
            _showBox.Text = "Show code";
            _showBox.ForeColor = Color.FromArgb(196, 168, 174);
            _showBox.SetBounds(24, 155, 110, 22);
            _showBox.CheckedChanged += delegate { _codeBox.UseSystemPasswordChar = !_showBox.Checked; };
            Controls.Add(_showBox);

            _rememberBox = new CheckBox();
            _rememberBox.Text = "Remember securely in Windows Credential Manager";
            _rememberBox.Checked = true;
            _rememberBox.ForeColor = Color.FromArgb(226, 210, 214);
            _rememberBox.SetBounds(24, 182, 392, 22);
            Controls.Add(_rememberBox);

            Label profLabel = new Label();
            profLabel.Text = "Default profile";
            profLabel.SetBounds(24, 214, 120, 22);
            Controls.Add(profLabel);

            _profileBox = new ComboBox();
            _profileBox.DropDownStyle = ComboBoxStyle.DropDownList;
            _profileBox.BackColor = Color.FromArgb(22, 10, 13);
            _profileBox.ForeColor = Color.FromArgb(248, 240, 242);
            _profileBox.Items.Add("Demo  (simulated replies — ready immediately)");
            _profileBox.Items.Add("Live  (local Ollama models)");
            _profileBox.SelectedIndex = initialProfile == "live" ? 1 : 0;
            _profileBox.SetBounds(140, 211, 276, 26);
            Controls.Add(_profileBox);

            int btnY = hasExisting ? 264 : 246;
            if (hasExisting)
            {
                Button clearBtn = new Button();
                clearBtn.Text = "Clear Saved";
                clearBtn.FlatStyle = FlatStyle.Flat;
                clearBtn.FlatAppearance.BorderColor = Color.FromArgb(110, 44, 52);
                clearBtn.BackColor = Color.FromArgb(34, 12, 16);
                clearBtn.ForeColor = Color.FromArgb(255, 148, 156);
                clearBtn.SetBounds(24, btnY, 106, 32);
                clearBtn.Click += delegate
                {
                    if (MessageBox.Show(this, "Remove your saved NYX access code from Windows Credential Manager?", "Clear Credentials", MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes)
                    {
                        NativeCreds.Delete();
                        Cleared = true;
                        DialogResult = DialogResult.Abort;
                        Close();
                    }
                };
                Controls.Add(clearBtn);
            }

            Button cancelBtn = new Button();
            cancelBtn.Text = "Cancel";
            cancelBtn.FlatStyle = FlatStyle.Flat;
            cancelBtn.FlatAppearance.BorderColor = Color.FromArgb(72, 42, 48);
            cancelBtn.BackColor = Color.FromArgb(20, 9, 12);
            cancelBtn.ForeColor = Color.FromArgb(210, 188, 192);
            cancelBtn.SetBounds(206, btnY, 86, 32);
            cancelBtn.DialogResult = DialogResult.Cancel;
            Controls.Add(cancelBtn);

            Button okBtn = new Button();
            okBtn.Text = primaryLabel;
            okBtn.FlatStyle = FlatStyle.Flat;
            okBtn.FlatAppearance.BorderSize = 0;
            okBtn.BackColor = Color.FromArgb(240, 72, 86);
            okBtn.ForeColor = Color.FromArgb(26, 6, 9);
            okBtn.Font = new Font("Segoe UI", 9.5f, FontStyle.Bold);
            okBtn.SetBounds(300, btnY, 116, 32);
            okBtn.Click += delegate
            {
                if (string.IsNullOrWhiteSpace(_codeBox.Text))
                {
                    MessageBox.Show(this, "Please enter a personal access code or click Generate.", "Access Code Required", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                    return;
                }
                DialogResult = DialogResult.OK;
                Close();
            };
            Controls.Add(okBtn);
            AcceptButton = okBtn;
            CancelButton = cancelBtn;
        }
    }

    internal sealed class SplashForm : Form
    {
        private readonly Label _statusLabel;

        public SplashForm(Icon appIcon, string profile)
        {
            FormBorderStyle = FormBorderStyle.None;
            StartPosition = FormStartPosition.CenterScreen;
            ClientSize = new Size(380, 150);
            BackColor = Color.FromArgb(9, 3, 5);
            ForeColor = Color.FromArgb(244, 236, 239);
            Icon = appIcon;
            ShowInTaskbar = true;
            Text = "NYX · Starting";

            Panel border = new Panel();
            border.Dock = DockStyle.Fill;
            border.Padding = new Padding(1);
            border.BackColor = Color.FromArgb(88, 28, 36);
            Controls.Add(border);

            Panel inner = new Panel();
            inner.Dock = DockStyle.Fill;
            inner.BackColor = Color.FromArgb(9, 3, 5);
            border.Controls.Add(inner);

            PictureBox pic = new PictureBox();
            pic.SizeMode = PictureBoxSizeMode.Zoom;
            pic.Image = appIcon.ToBitmap();
            pic.SetBounds(28, 42, 62, 62);
            inner.Controls.Add(pic);

            Label brand = new Label();
            brand.Text = "NYX  POLYBRAIN";
            brand.Font = new Font("Segoe UI", 13f, FontStyle.Bold);
            brand.ForeColor = Color.FromArgb(255, 244, 240);
            brand.SetBounds(110, 44, 240, 28);
            inner.Controls.Add(brand);

            _statusLabel = new Label();
            _statusLabel.Text = "Starting " + profile + " runtime…";
            _statusLabel.Font = new Font("Consolas", 9f);
            _statusLabel.ForeColor = Color.FromArgb(240, 92, 106);
            _statusLabel.SetBounds(110, 78, 246, 26);
            inner.Controls.Add(_statusLabel);
        }

        public void SetStatus(string text)
        {
            if (InvokeRequired)
            {
                BeginInvoke((Action)(() => SetStatus(text)));
                return;
            }
            _statusLabel.Text = text;
        }
    }

    internal sealed class TrayAppContext : ApplicationContext
    {
        private readonly NotifyIcon _tray;
        private readonly Process _backend;
        private readonly string _origin;
        private readonly int _port;
        private readonly string _profile;
        private readonly string _repoRoot;
        private string _sessionCode;
        private readonly System.Windows.Forms.Timer _watchTimer;
        private readonly Icon _appIcon;

        public TrayAppContext(Process backend, string origin, int port, string profile, string repoRoot, string sessionCode, Icon appIcon)
        {
            _backend = backend;
            _origin = origin;
            _port = port;
            _profile = profile;
            _repoRoot = repoRoot;
            _sessionCode = sessionCode;
            _appIcon = appIcon;

            ContextMenuStrip menu = new ContextMenuStrip();
            menu.Items.Add("Open NYX HUD", null, delegate { OpenHudAgain(); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Manage Access Code…", null, delegate { ManageCredentials(); });
            menu.Items.Add("Clear Saved Access Code", null, delegate { ClearCredentials(); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Create Desktop Shortcut", null, delegate { Program.CreateDesktopShortcut(_repoRoot, true); });
            menu.Items.Add("View Backend Log", null, delegate { OpenLog(); });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("Stop NYX && Exit", null, delegate { StopAndExit(); });

            _tray = new NotifyIcon();
            _tray.Icon = _appIcon;
            _tray.Text = "NYX · Polybrain (" + _profile + ")";
            _tray.ContextMenuStrip = menu;
            _tray.Visible = true;
            _tray.DoubleClick += delegate { OpenHudAgain(); };

            _watchTimer = new System.Windows.Forms.Timer();
            _watchTimer.Interval = 1500;
            _watchTimer.Tick += delegate
            {
                if (_backend.HasExited)
                {
                    CleanupAndExit();
                }
            };
            _watchTimer.Start();
        }

        private void OpenHudAgain()
        {
            string code = NativeCreds.Read() ?? _sessionCode;
            int status;
            string ticket = BackendClient.RequestHandoffTicket(_origin, code, out status);
            if (!string.IsNullOrEmpty(ticket))
            {
                BackendClient.OpenHudWindow(_origin, ticket);
            }
            else if (status == 403 && !string.IsNullOrEmpty(_sessionCode))
            {
                ticket = BackendClient.RequestHandoffTicket(_origin, _sessionCode, out status);
                if (!string.IsNullOrEmpty(ticket))
                {
                    BackendClient.OpenHudWindow(_origin, ticket);
                    return;
                }
                MessageBox.Show("The remembered access code does not match the running NYX instance. Restart NYX to apply the new code.", "NYX Authentication", MessageBoxButtons.OK, MessageBoxIcon.Warning);
            }
            else
            {
                BackendClient.OpenHudWindow(_origin, null);
            }
        }

        private void ManageCredentials()
        {
            bool exists = !string.IsNullOrEmpty(NativeCreds.Read());
            using (CredentialsDialog dlg = new CredentialsDialog(
                "Manage Access Code",
                "Update or clear the personal access code saved in Windows Credential Manager. Changes apply on next launch.",
                _profile,
                exists,
                "Save",
                _appIcon))
            {
                DialogResult res = dlg.ShowDialog();
                if (res == DialogResult.OK)
                {
                    if (dlg.Remember)
                    {
                        if (!NativeCreds.Write(dlg.AccessCode))
                            MessageBox.Show("Could not write to Windows Credential Manager.", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    }
                    LauncherConfig cfg = new LauncherConfig { profile = dlg.SelectedProfile, repoRoot = _repoRoot };
                    JsonHelper.Write(AppPaths.ConfigFile, cfg);
                    MessageBox.Show("Saved. Restart NYX to apply the updated access code or profile.", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
            }
        }

        private void ClearCredentials()
        {
            if (MessageBox.Show("Remove your saved NYX access code from Windows Credential Manager?", "Clear Credentials", MessageBoxButtons.YesNo, MessageBoxIcon.Question) == DialogResult.Yes)
            {
                NativeCreds.Delete();
                MessageBox.Show("Saved access code cleared. Next launch will ask you to configure a new one.", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Information);
            }
        }

        private void OpenLog()
        {
            try
            {
                if (File.Exists(AppPaths.LogFile)) Process.Start("notepad.exe", AppPaths.LogFile);
                else MessageBox.Show("No backend log found yet.", "NYX");
            }
            catch { }
        }

        private void StopAndExit()
        {
            _watchTimer.Stop();
            try
            {
                if (!_backend.HasExited)
                {
                    _backend.Kill();
                    _backend.WaitForExit(3000);
                }
            }
            catch { }
            CleanupAndExit();
        }

        private void CleanupAndExit()
        {
            _watchTimer.Stop();
            try { if (File.Exists(AppPaths.InstanceFile)) File.Delete(AppPaths.InstanceFile); } catch { }
            _tray.Visible = false;
            _tray.Dispose();
            ExitThread();
        }
    }

    internal static class Program
    {
        private static readonly object LogLock = new object();

        [STAThread]
        private static void Main(string[] args)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            Icon appIcon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
            string argProfile = null;
            bool manageCreds = false;
            bool clearCreds = false;
            bool makeShortcut = false;
            bool noWindow = false;

            for (int i = 0; i < args.Length; i++)
            {
                string a = args[i].ToLowerInvariant();
                if (a == "--credentials") manageCreds = true;
                else if (a == "--clear-credentials") clearCreds = true;
                else if (a == "--create-shortcut") makeShortcut = true;
                else if (a == "--no-window") noWindow = true;
                else if (a == "--profile" && i + 1 < args.Length) { argProfile = args[++i].ToLowerInvariant(); }
            }

            LauncherConfig cfg = JsonHelper.Read<LauncherConfig>(AppPaths.ConfigFile) ?? new LauncherConfig();
            string repoRoot = ResolveRepoRoot(cfg.repoRoot);
            if (repoRoot == null)
            {
                MessageBox.Show("Could not locate the NYX repository (.venv and src\\nyx). Keep NYX.exe inside the NYX folder or launch it from there once.", "NYX Launcher", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            string profile = (argProfile == "live" || argProfile == "demo") ? argProfile : (cfg.profile == "live" ? "live" : "demo");
            JsonHelper.Write(AppPaths.ConfigFile, new LauncherConfig { profile = profile, repoRoot = repoRoot });

            if (makeShortcut)
            {
                CreateDesktopShortcut(repoRoot, true);
                return;
            }
            if (clearCreds)
            {
                NativeCreds.Delete();
                MessageBox.Show("Saved NYX access code cleared from Windows Credential Manager.", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Information);
                return;
            }
            if (manageCreds)
            {
                bool exists = !string.IsNullOrEmpty(NativeCreds.Read());
                using (CredentialsDialog dlg = new CredentialsDialog(
                    "Manage Access Code",
                    "Save, update, or clear your personal NYX access code in Windows Credential Manager.",
                    profile,
                    exists,
                    "Save",
                    appIcon))
                {
                    if (dlg.ShowDialog() == DialogResult.OK)
                    {
                        if (dlg.Remember && !NativeCreds.Write(dlg.AccessCode))
                            MessageBox.Show("Could not save to Windows Credential Manager.", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Error);
                        JsonHelper.Write(AppPaths.ConfigFile, new LauncherConfig { profile = dlg.SelectedProfile, repoRoot = repoRoot });
                    }
                }
                return;
            }

            bool createdNew;
            using (Mutex mutex = new Mutex(true, @"Local\NYX-Polybrain-Launcher-v1", out createdNew))
            {
                // Detect already-running healthy NYX backend (even if launched without holding our mutex).
                InstanceState existing = JsonHelper.Read<InstanceState>(AppPaths.InstanceFile);
                if (existing != null && !string.IsNullOrEmpty(existing.origin))
                {
                    bool desktopReady;
                    if (BackendClient.ProbeHealth(existing.origin, out desktopReady))
                    {
                        AttachToRunning(existing, desktopReady, profile, repoRoot, appIcon, noWindow);
                        return;
                    }
                }

                if (!createdNew)
                {
                    MessageBox.Show("NYX is already starting. Please wait a moment.", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Information);
                    return;
                }

                string accessCode = NativeCreds.Read();
                if (string.IsNullOrEmpty(accessCode))
                {
                    using (CredentialsDialog setup = new CredentialsDialog(
                        "NYX First-Time Setup",
                        "Set a personal access code to protect your local NYX instance. When remembered, NYX.exe signs you in automatically using Windows Credential Manager.",
                        profile,
                        false,
                        "Save & Launch",
                        appIcon))
                    {
                        if (setup.ShowDialog() != DialogResult.OK) return;
                        accessCode = setup.AccessCode;
                        profile = setup.SelectedProfile;
                        if (setup.Remember && !NativeCreds.Write(accessCode))
                        {
                            MessageBox.Show("Warning: could not store your access code in Windows Credential Manager. Continuing for this session only.", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Warning);
                        }
                        JsonHelper.Write(AppPaths.ConfigFile, new LauncherConfig { profile = profile, repoRoot = repoRoot });
                    }
                }

                string pythonExe = Path.Combine(repoRoot, @".venv\Scripts\python.exe");
                if (!File.Exists(pythonExe))
                {
                    MessageBox.Show("Python environment not found at:\n" + pythonExe, "NYX Startup Error", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }

                using (SplashForm splash = new SplashForm(appIcon, profile))
                {
                    if (!noWindow) splash.Show();
                    Application.DoEvents();

                    // Auto-initialize profile config on first run (never touches existing config).
                    string profileCfg = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".nyx", profile, "config.toml");
                    if (!File.Exists(profileCfg))
                    {
                        splash.SetStatus("Initializing " + profile + " profile…");
                        string initErr;
                        if (!RunInit(pythonExe, repoRoot, profile, out initErr))
                        {
                            splash.Close();
                            ShowStartupError("Failed to initialize the NYX " + profile + " profile.", initErr);
                            return;
                        }
                    }

                    splash.SetStatus("Starting backend service…");
                    string origin;
                    int port;
                    string launchErr;
                    Process backend = StartBackend(pythonExe, repoRoot, profile, accessCode, out origin, out port, out launchErr, splash);
                    if (backend == null)
                    {
                        splash.Close();
                        ShowStartupError("NYX backend failed to start.", launchErr);
                        return;
                    }

                    splash.SetStatus("Authenticating workspace…");
                    int status;
                    string ticket = BackendClient.RequestHandoffTicket(origin, accessCode, out status);
                    if (string.IsNullOrEmpty(ticket))
                    {
                        splash.Close();
                        try { if (!backend.HasExited) backend.Kill(); } catch { }
                        ShowStartupError("NYX started, but automatic desktop authentication failed (HTTP " + status + ").", "Check your saved access code via NYX.exe --credentials.");
                        return;
                    }

                    JsonHelper.Write(AppPaths.InstanceFile, new InstanceState
                    {
                        pid = backend.Id,
                        port = port,
                        profile = profile,
                        origin = origin,
                        startedAt = DateTime.UtcNow.ToString("o")
                    });

                    splash.Close();
                    if (!noWindow)
                    {
                        BackendClient.OpenHudWindow(origin, ticket);
                    }

                    Application.Run(new TrayAppContext(backend, origin, port, profile, repoRoot, accessCode, appIcon));
                }
            }
        }

        private static void AttachToRunning(InstanceState existing, bool desktopReady, string profile, string repoRoot, Icon appIcon, bool noWindow)
        {
            if (noWindow) return;
            if (!desktopReady)
            {
                BackendClient.OpenHudWindow(existing.origin, null);
                return;
            }
            string code = NativeCreds.Read();
            int status = 0;
            string ticket = !string.IsNullOrEmpty(code)
                ? BackendClient.RequestHandoffTicket(existing.origin, code, out status)
                : null;
            if (!string.IsNullOrEmpty(ticket))
            {
                BackendClient.OpenHudWindow(existing.origin, ticket);
                return;
            }
            using (CredentialsDialog dlg = new CredentialsDialog(
                "Connect to Running NYX",
                status == 403
                    ? "Your saved access code does not match the running NYX instance. Enter the active code to open NYX."
                    : "Enter your access code to connect to the running NYX instance.",
                existing.profile ?? profile,
                !string.IsNullOrEmpty(code),
                "Connect",
                appIcon))
            {
                if (dlg.ShowDialog() != DialogResult.OK) return;
                ticket = BackendClient.RequestHandoffTicket(existing.origin, dlg.AccessCode, out status);
                if (string.IsNullOrEmpty(ticket))
                {
                    MessageBox.Show("Authentication failed (HTTP " + status + ").", "NYX", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }
                if (dlg.Remember) NativeCreds.Write(dlg.AccessCode);
                BackendClient.OpenHudWindow(existing.origin, ticket);
            }
        }

        private static string ResolveRepoRoot(string saved)
        {
            string exeDir = Path.GetDirectoryName(Application.ExecutablePath);
            string[] checks = new string[]
            {
                exeDir,
                Directory.GetParent(exeDir) != null ? Directory.GetParent(exeDir).FullName : null,
                saved
            };
            foreach (string c in checks)
            {
                if (!string.IsNullOrEmpty(c) && Directory.Exists(Path.Combine(c, "src", "nyx")))
                    return Path.GetFullPath(c);
            }
            return null;
        }

        private static bool RunInit(string pythonExe, string repoRoot, string profile, out string error)
        {
            error = "";
            ProcessStartInfo psi = new ProcessStartInfo(pythonExe, "-m nyx.cli init --profile " + profile);
            psi.WorkingDirectory = repoRoot;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            using (Process p = Process.Start(psi))
            {
                string stderr = p.StandardError.ReadToEnd();
                p.StandardOutput.ReadToEnd();
                if (!p.WaitForExit(15000))
                {
                    try { p.Kill(); } catch { }
                    error = "Timed out initializing profile.";
                    return false;
                }
                if (p.ExitCode != 0)
                {
                    error = stderr;
                    return false;
                }
                return true;
            }
        }

        private static void AppendLog(string line)
        {
            lock (LogLock)
            {
                try
                {
                    File.AppendAllText(AppPaths.LogFile, "[" + DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "] " + line + Environment.NewLine, Encoding.UTF8);
                }
                catch { }
            }
        }

        private static Process StartBackend(string pythonExe, string repoRoot, string profile, string accessCode, out string origin, out int port, out string error, SplashForm splash)
        {
            origin = null;
            port = 0;
            error = "";
            AppendLog("=== Launching NYX backend (profile=" + profile + ") ===");

            ProcessStartInfo psi = new ProcessStartInfo(pythonExe, "-m nyx.cli serve --profile " + profile + " --port 0");
            psi.WorkingDirectory = repoRoot;
            psi.UseShellExecute = false;
            psi.CreateNoWindow = true;
            psi.RedirectStandardOutput = true;
            psi.RedirectStandardError = true;
            psi.StandardOutputEncoding = Encoding.UTF8;
            psi.StandardErrorEncoding = Encoding.UTF8;
            psi.EnvironmentVariables["PYTHONUTF8"] = "1";
            // Pass the owner's access code strictly in child process memory (never argv, stdout, or disk).
            psi.EnvironmentVariables["NYX_DESKTOP_CODE"] = accessCode;

            string foundOrigin = null;
            StringBuilder errBuf = new StringBuilder();
            Process proc = new Process();
            proc.StartInfo = psi;
            proc.OutputDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (string.IsNullOrEmpty(e.Data)) return;
                AppendLog("[OUT] " + e.Data);
                Match m = Regex.Match(e.Data, @"Open\s+(http://127\.0\.0\.1:([0-9]+))");
                if (m.Success) foundOrigin = m.Groups[1].Value;
            };
            proc.ErrorDataReceived += delegate(object s, DataReceivedEventArgs e)
            {
                if (string.IsNullOrEmpty(e.Data)) return;
                AppendLog("[ERR] " + e.Data);
                lock (errBuf)
                {
                    if (errBuf.Length < 4000) errBuf.AppendLine(e.Data);
                }
            };

            try
            {
                proc.Start();
                proc.BeginOutputReadLine();
                proc.BeginErrorReadLine();
            }
            catch (Exception ex)
            {
                error = ex.Message;
                return null;
            }

            Stopwatch sw = Stopwatch.StartNew();
            while (sw.Elapsed.TotalSeconds < 25.0)
            {
                if (proc.HasExited)
                {
                    Thread.Sleep(150);
                    lock (errBuf) { error = errBuf.ToString().Trim(); }
                    if (string.IsNullOrEmpty(error)) error = "Backend exited with code " + proc.ExitCode + ".";
                    return null;
                }
                if (foundOrigin != null)
                {
                    bool desktopReady;
                    if (BackendClient.ProbeHealth(foundOrigin, out desktopReady))
                    {
                        origin = foundOrigin;
                        port = new Uri(foundOrigin).Port;
                        return proc;
                    }
                    splash.SetStatus("Waiting for runtime health check…");
                }
                Application.DoEvents();
                Thread.Sleep(60);
            }

            try { if (!proc.HasExited) proc.Kill(); } catch { }
            error = "Timed out waiting for NYX backend to respond on loopback.\n" + errBuf.ToString();
            return null;
        }

        private static void ShowStartupError(string title, string details)
        {
            string msg = title;
            if (!string.IsNullOrWhiteSpace(details))
                msg += "\n\n" + details;
            msg += "\n\nLog file:\n" + AppPaths.LogFile + "\n\nOpen the log file now?";
            if (MessageBox.Show(msg, "NYX Startup Error", MessageBoxButtons.YesNo, MessageBoxIcon.Error) == DialogResult.Yes)
            {
                try { if (File.Exists(AppPaths.LogFile)) Process.Start("notepad.exe", AppPaths.LogFile); } catch { }
            }
        }

        public static void CreateDesktopShortcut(string repoRoot, bool showConfirm)
        {
            try
            {
                string desktop = Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory);
                string lnkPath = Path.Combine(desktop, "NYX.lnk");
                string exePath = Application.ExecutablePath;
                Type shellType = Type.GetTypeFromProgID("WScript.Shell");
                object shell = Activator.CreateInstance(shellType);
                object shortcut = shellType.InvokeMember("CreateShortcut", System.Reflection.BindingFlags.InvokeMethod, null, shell, new object[] { lnkPath });
                Type scType = shortcut.GetType();
                scType.InvokeMember("TargetPath", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { exePath });
                scType.InvokeMember("WorkingDirectory", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { repoRoot });
                scType.InvokeMember("Description", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { "Launch NYX Polybrain" });
                scType.InvokeMember("IconLocation", System.Reflection.BindingFlags.SetProperty, null, shortcut, new object[] { exePath + ",0" });
                scType.InvokeMember("Save", System.Reflection.BindingFlags.InvokeMethod, null, shortcut, null);
                if (showConfirm)
                {
                    MessageBox.Show("Desktop shortcut created at:\n" + lnkPath, "NYX", MessageBoxButtons.OK, MessageBoxIcon.Information);
                }
            }
            catch (Exception ex)
            {
                MessageBox.Show("Could not create desktop shortcut: " + ex.Message, "NYX", MessageBoxButtons.OK, MessageBoxIcon.Error);
            }
        }
    }
}
