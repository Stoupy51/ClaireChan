// Run elevated, it reads the keys of ClaireChan's shortcuts while a window run as administrator has the focus, where Windows
// hides the keyboard from ClaireChan (push_to_talk.py). It reads the 8 keys ClaireChan asks for in the shared memory ClaireChan
// creates, ClaireChanKeys, and writes into one it creates itself, ClaireChanKeysState, which only an administrator may write and
// the session only read: the tick of the copy, then two rows of 8 bytes, the keys read and 1 for each one down. Any program of
// the session may write in ClaireChanKeys, so it reads only the keys of keys.txt beside it, which install.ps1 writes from her
// config in a folder only an administrator may change: asked for any other key, it never tells it down.
// The Task Scheduler runs a single instance of it; two run by hand would only write the same bytes.
using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;

static class KeyRelay {
	const string REQUESTS = "ClaireChanKeys";
	const string STATE = "ClaireChanKeysState";
	// Full access for the administrators and SYSTEM, reading only for the interactive users, ClaireChan among them
	const string STATE_SDDL = "D:P(A;;GA;;;BA)(A;;GA;;;SY)(A;;GR;;;IU)";
	const int KEYS = 8;
	const int TICK = 8;
	const int SEEN = TICK;
	const int PRESSED = SEEN + KEYS;
	const int STATE_SIZE = PRESSED + KEYS;
	const uint FILE_MAP_WRITE = 0x2;
	const uint FILE_MAP_READ = 0x4;
	const uint PAGE_READWRITE = 0x4;
	const uint SDDL_REVISION_1 = 1;
	const int ERROR_ALREADY_EXISTS = 183;
	static readonly IntPtr INVALID_HANDLE_VALUE = new IntPtr(-1);
	const int POLL_MS = 20;
	const int RETRY_MS = 1000;

	[StructLayout(LayoutKind.Sequential)]
	struct SecurityAttributes {
		public int length;
		public IntPtr descriptor;
		public bool inherit;
	}

	[DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
	[DllImport("kernel32.dll")] static extern ulong GetTickCount64();
	[DllImport("kernel32.dll", CharSet = CharSet.Unicode)] static extern IntPtr OpenFileMappingW(uint access, bool inherit, string name);
	[DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
	static extern IntPtr CreateFileMappingW(IntPtr file, ref SecurityAttributes attributes, uint protect, uint high, uint low, string name);
	[DllImport("kernel32.dll")] static extern IntPtr MapViewOfFile(IntPtr mapping, uint access, uint high, uint low, UIntPtr size);
	[DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
	[DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
	static extern bool ConvertStringSecurityDescriptorToSecurityDescriptorW(string sddl, uint revision, out IntPtr descriptor, IntPtr size);

	static void Main() {
		bool[] allowed = new bool[256];
		foreach (string line in File.ReadAllLines(Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "keys.txt"))) {
			int key;
			if (int.TryParse(line.Trim(), out key) && key > 0 && key < 0xFF) allowed[key] = true;
		}
		IntPtr state = CreateState();
		IntPtr requests = OpenRequests();
		while (true) {
			for (int index = 0; index < KEYS; index++) {
				int key = Marshal.ReadByte(requests, index);
				bool down = allowed[key] && (GetAsyncKeyState(key) & 0x8000) != 0;
				// The key's name after its state, so that a copy read halfway never gives a new key the state of the one before
				Marshal.WriteByte(state, PRESSED + index, (byte)(down ? 1 : 0));
				Marshal.WriteByte(state, SEEN + index, (byte)key);
			}
			Marshal.WriteInt64(state, (long)GetTickCount64());
			Thread.Sleep(POLL_MS);
		}
	}

	// Created here, never opened: one that exists already was made by another program of the session, which could write in it.
	// ClaireChan lets go of a stale state, so the name frees itself once that program quits.
	static IntPtr CreateState() {
		IntPtr descriptor;
		if (!ConvertStringSecurityDescriptorToSecurityDescriptorW(STATE_SDDL, SDDL_REVISION_1, out descriptor, IntPtr.Zero)) {
			throw new InvalidOperationException("Bad security descriptor: " + Marshal.GetLastWin32Error());
		}
		SecurityAttributes attributes = new SecurityAttributes();
		attributes.length = Marshal.SizeOf(typeof(SecurityAttributes));
		attributes.descriptor = descriptor;
		while (true) {
			IntPtr mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, ref attributes, PAGE_READWRITE, 0, (uint)STATE_SIZE, STATE);
			bool squatted = Marshal.GetLastWin32Error() == ERROR_ALREADY_EXISTS;
			if (mapping != IntPtr.Zero && !squatted) {
				IntPtr view = MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, (UIntPtr)STATE_SIZE);
				if (view != IntPtr.Zero) return view;
			}
			if (mapping != IntPtr.Zero) CloseHandle(mapping);
			Thread.Sleep(RETRY_MS);
		}
	}

	// Opened only, never created: ClaireChan, not elevated, could not open a mapping made here. Kept for good, even once
	// ClaireChan quits: its next start opens the same mapping, which this view keeps alive.
	static IntPtr OpenRequests() {
		while (true) {
			IntPtr mapping = OpenFileMappingW(FILE_MAP_READ, false, REQUESTS);
			if (mapping != IntPtr.Zero) {
				IntPtr view = MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, (UIntPtr)KEYS);
				if (view != IntPtr.Zero) return view;
				CloseHandle(mapping);
			}
			Thread.Sleep(RETRY_MS);
		}
	}
}
