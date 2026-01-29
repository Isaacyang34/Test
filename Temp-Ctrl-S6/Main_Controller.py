import tkinter as tk
from tkinter import messagebox
from tkinter import ttk
import serial
import serial.tools.list_ports
import time
import threading
import os
import csv
from datetime import datetime
import matplotlib
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.dates as mdates
import random

# 設定 Matplotlib 後端
matplotlib.use("TkAgg")

# ==========================================
# 1. 模擬與硬體類別 (無變更)
# ==========================================
class SerialManager:
    def __init__(self): self.ser = None
    def connect(self, port):
        try:
            self.ser = serial.Serial(port, 115200, timeout=1); time.sleep(2) 
            return True, "Connected"
        except Exception as e: return False, str(e)
    def close(self):
        if self.ser: self.ser.close(); self.ser = None
    def send_command(self, cmd):
        if self.ser and self.ser.is_open:
            try: self.ser.write(cmd.encode())
            except: pass
    def read_line(self):
        if self.ser and self.ser.is_open and self.ser.in_waiting:
            try: return self.ser.readline().decode().strip()
            except: return None
        return None

class MockSerialManager:
    def __init__(self):
        self.connected = False; self.current_temp = 25.0
        self.heating = False; self.cooling = False
        self.min_limit = 20.0; self.max_limit = 150.0
        self.heat_rate = 0.2; self.cool_rate = 0.15
        self.noise_val = 0.2 
        
    def set_params(self, min_val, max_val, h_rate, c_rate, noise_val):
        self.min_limit = min_val; self.max_limit = max_val
        self.heat_rate = h_rate; self.cool_rate = c_rate
        self.noise_val = noise_val 

    def connect(self, port): self.connected = True; return True, "Simulated OK"
    def close(self): self.connected = False
    def send_command(self, cmd):
        if cmd == 'A': self.heating = True; self.cooling = False
        elif cmd == 'B': self.heating = False; self.cooling = True
        elif cmd in ['a', 'b']: 
            if cmd == 'a': self.heating = False
            if cmd == 'b': self.cooling = False
    def read_line(self):
        if not self.connected: return None
        if self.noise_val > 0: noise = random.uniform(-self.noise_val, self.noise_val)
        else: noise = 0.0
        
        if self.heating:
            if self.current_temp < self.max_limit: self.current_temp += self.heat_rate
        elif self.cooling:
            if self.current_temp > self.min_limit: self.current_temp -= self.cool_rate
        else:
            target = 25.0; step = 0.05; diff = target - self.current_temp
            if abs(diff) < step: self.current_temp = target
            else: self.current_temp += step if diff > 0 else -step
            
        self.current_temp = max(self.min_limit, min(self.max_limit, self.current_temp))
        return f"T:{self.current_temp + noise:.2f}"

# ==========================================
# 2. 主控端 GUI (V31 - 溫差警示版)
# ==========================================
class MainController:
    def __init__(self, root):
        self.root = root
        self.root.title("S6-DUTY 主控端 (V31)")
        self.root.geometry("600x900")
        
        # 綁定視窗關閉事件
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        self.arduino = None
        self.is_running = False
        self.temp_monitoring = True
        
        # 檔案初始化
        self.log_filename = f"Log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        with open(self.log_filename, 'w', newline='') as f: 
            csv.writer(f).writerow(["Timestamp", "Temp"])

        # 預覽圖緩衝區
        self.preview_times = []
        self.preview_temps = []

        # 控制變數
        self.var_cycle = tk.DoubleVar(value=20.0)
        self.var_t1 = tk.DoubleVar(value=10.0)
        self.var_duty = tk.DoubleVar(value=50.0)
        self.var_input_mode = tk.StringVar(value="time")
        
        self.var_t1.trace_add("write", self.on_t1_change)
        self.var_duty.trace_add("write", self.on_duty_change)
        self.var_cycle.trace_add("write", self.on_cycle_change)
        
        # 峰值分析
        self.peak_buffer = [] 
        self.local_max = -999.0; self.local_min = 999.0; self.state_seeking_peak = True

        self.setup_ui()
        
        # 啟動後台執行緒
        threading.Thread(target=self.simulation_loop, daemon=True).start()
        
        # 啟動預覽圖更新
        self.root.after(1000, self.update_preview_chart)
        
        self.update_input_state()
        self.update_ui_state(False)

    def on_closing(self):
        self.is_running = False       
        self.temp_monitoring = False  
        if self.arduino: self.arduino.close()
        self.root.destroy()          

    def safe_config(self, widget, **kwargs):
        try:
            if self.temp_monitoring: 
                widget.config(**kwargs)
        except Exception: pass

    def setup_ui(self):
        main_frame = tk.Frame(self.root, padx=10, pady=5)
        main_frame.pack(fill=tk.BOTH, expand=True)

        tk.Label(main_frame, text=f"寫入檔案: {self.log_filename}", fg="blue", font=("Arial", 9)).pack(pady=(5, 10))

        # ==========================================================
        # 區域 A: 上方控制區
        # ==========================================================
        nb_ctrl = ttk.Notebook(main_frame)
        nb_ctrl.pack(fill=tk.X, pady=5)
        
        tab_main = tk.Frame(nb_ctrl); tab_sim = tk.Frame(nb_ctrl) 
        nb_ctrl.add(tab_main, text="系統與控制 (Main)")  
        nb_ctrl.add(tab_sim, text="模擬設定 (Sim)")      

        # --- A1. 分頁內容：系統與控制 ---
        f_main_inner = tk.Frame(tab_main, padx=10, pady=10)
        f_main_inner.pack(fill=tk.BOTH)

        # Part 1: 硬體連線
        f_conn = tk.LabelFrame(f_main_inner, text="1. 硬體連線", padx=5, pady=5, fg="blue")
        f_conn.pack(fill=tk.X, pady=(0, 10))
        
        tk.Label(f_conn, text="COM:").pack(side=tk.LEFT)
        self.cmb_ports = ttk.Combobox(f_conn, width=8); self.cmb_ports.pack(side=tk.LEFT, padx=5)
        self.btn_refresh = tk.Button(f_conn, text="R", width=2, command=self.refresh_ports); self.btn_refresh.pack(side=tk.LEFT)
        self.btn_conn = tk.Button(f_conn, text="連線", command=self.connect_real); self.btn_conn.pack(side=tk.LEFT, padx=5)
        self.btn_sim = tk.Button(f_conn, text="模擬", command=self.connect_sim); self.btn_sim.pack(side=tk.LEFT)
        self.btn_disc = tk.Button(f_conn, text="斷開", command=self.disconnect); self.btn_disc.pack(side=tk.LEFT, padx=5)
        self.refresh_ports()

        # Part 2: 繼電器控制
        f_relay_group = tk.LabelFrame(f_main_inner, text="2. 繼電器運作控制", padx=5, pady=5, fg="blue")
        f_relay_group.pack(fill=tk.X)

        self.cmb_mode = ttk.Combobox(f_relay_group, values=["連動交替: 常開", "觸發模式: 脈衝1秒"], state="readonly")
        self.cmb_mode.current(0); self.cmb_mode.pack(pady=5)
        self.cmb_mode.bind("<<ComboboxSelected>>", self.on_mode_change)

        f_r1 = tk.Frame(f_relay_group); f_r1.pack(fill=tk.X, pady=2)
        tk.Label(f_r1, text="總週期:").pack(side=tk.LEFT)
        tk.Entry(f_r1, textvariable=self.var_cycle, width=6).pack(side=tk.LEFT)
        
        f_r2 = tk.Frame(f_relay_group); f_r2.pack(fill=tk.X, pady=5)
        self.rb_time = tk.Radiobutton(f_r2, text="T1時間", variable=self.var_input_mode, value="time", command=self.update_input_state)
        self.rb_time.pack(side=tk.LEFT)
        self.rb_duty = tk.Radiobutton(f_r2, text="Duty%", variable=self.var_input_mode, value="duty", command=self.update_input_state)
        self.rb_duty.pack(side=tk.LEFT)

        f_r3 = tk.Frame(f_relay_group); f_r3.pack(fill=tk.X)
        tk.Label(f_r3, text="T1:").pack(side=tk.LEFT)
        self.ent_t1 = tk.Entry(f_r3, textvariable=self.var_t1, width=6); self.ent_t1.pack(side=tk.LEFT)
        tk.Label(f_r3, text=" Duty:").pack(side=tk.LEFT)
        self.ent_duty = tk.Entry(f_r3, textvariable=self.var_duty, width=6); self.ent_duty.pack(side=tk.LEFT)

        # 啟動按鈕
        f_btn = tk.Frame(f_relay_group, pady=10); f_btn.pack()
        self.btn_start = tk.Button(f_btn, text="開始運作", bg="#abebc6", width=12, command=self.start_cycle)
        self.btn_start.pack(side=tk.LEFT, padx=5)
        self.btn_stop = tk.Button(f_btn, text="停止", bg="#fadbd8", width=12, command=self.stop_cycle)
        self.btn_stop.pack(side=tk.LEFT, padx=5)
        
        self.lbl_status = tk.Label(f_relay_group, text="待機", fg="gray"); self.lbl_status.pack()
        self.lbl_countdown = tk.Label(f_relay_group, text="--.- s", font=("Arial", 14, "bold"), fg="#e67e22")
        self.lbl_countdown.pack()

        # --- A2. 分頁內容：模擬設定 ---
        f_sim_inner = tk.Frame(tab_sim, padx=10, pady=10)
        f_sim_inner.pack(fill=tk.BOTH)

        f_sp = tk.LabelFrame(f_sim_inner, text="模擬參數設定 (僅模擬模式有效)", padx=5, pady=5)
        f_sp.pack(fill=tk.X, pady=10)
        
        tk.Label(f_sp, text="範圍:").grid(row=0, column=0)
        self.ent_min = tk.Entry(f_sp, width=3); self.ent_min.insert(0, "20"); self.ent_min.grid(row=0, column=1)
        tk.Label(f_sp, text="~").grid(row=0, column=2)
        self.ent_max = tk.Entry(f_sp, width=3); self.ent_max.insert(0, "150"); self.ent_max.grid(row=0, column=3)
        
        tk.Label(f_sp, text=" 升速:", fg="red").grid(row=1, column=0)
        self.ent_heat = tk.Entry(f_sp, width=4); self.ent_heat.insert(0, "0.2"); self.ent_heat.grid(row=1, column=1)
        tk.Label(f_sp, text=" 降速:", fg="green").grid(row=1, column=2)
        self.ent_cool = tk.Entry(f_sp, width=4); self.ent_cool.insert(0, "0.15"); self.ent_cool.grid(row=1, column=3)
        
        tk.Label(f_sp, text=" 雜訊:", fg="blue").grid(row=2, column=0)
        self.ent_noise = tk.Entry(f_sp, width=4); self.ent_noise.insert(0, "0.2"); self.ent_noise.grid(row=2, column=1)

        # ==========================================================
        # 區域 B: 監控分頁區
        # ==========================================================
        self.nb_monitor = ttk.Notebook(main_frame)
        self.nb_monitor.pack(fill=tk.BOTH, expand=True, pady=10)

        self.tab_live = tk.Frame(self.nb_monitor, padx=5, pady=5)
        self.tab_peaks = tk.Frame(self.nb_monitor, padx=5, pady=5)

        self.nb_monitor.add(self.tab_live, text="  即時監看 (Live)  ")
        self.nb_monitor.add(self.tab_peaks, text="  峰值紀錄 (History)  ")

        # --- B1. 即時監看 ---
        self.lbl_temp = tk.Label(self.tab_live, text="--.- °C", font=("Arial", 20, "bold"), fg="#2980b9")
        self.lbl_temp.pack(pady=10)

        self.chart_frame = tk.LabelFrame(self.tab_live, text="即時趨勢 (初始化...)", padx=5, pady=5)
        self.chart_frame.pack(fill=tk.BOTH, expand=True)
        
        self.fig, self.ax = plt.subplots(figsize=(5, 3), dpi=80) 
        self.fig.subplots_adjust(left=0.1, right=0.95, top=0.9, bottom=0.25)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.chart_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        # --- B2. 峰值紀錄 ---
        f_pk_top = tk.Frame(self.tab_peaks); f_pk_top.pack(fill=tk.X, pady=5)
        self.btn_clr_peak = tk.Button(f_pk_top, text="清除紀錄", command=self.reset_peaks); self.btn_clr_peak.pack(side=tk.LEFT)
        self.lbl_peak_diff = tk.Label(f_pk_top, text="Max-Min: --", font=("Arial", 10, "bold"), fg="#e67e22")
        self.lbl_peak_diff.pack(side=tk.RIGHT)

        self.list_peaks = tk.Listbox(self.tab_peaks, font=("Courier", 10), height=15)
        self.list_peaks.pack(fill=tk.BOTH, side=tk.LEFT, expand=True)
        sb = tk.Scrollbar(self.tab_peaks, orient="vertical", command=self.list_peaks.yview)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.list_peaks.config(yscrollcommand=sb.set)

    # --- 核心邏輯 ---
    def simulation_loop(self):
        last_analysis = time.time()
        while self.temp_monitoring:
            if self.arduino:
                if isinstance(self.arduino, MockSerialManager):
                    try:
                        mn = float(self.ent_min.get()); mx = float(self.ent_max.get())
                        hr = float(self.ent_heat.get()); cr = float(self.ent_cool.get())
                        nv = float(self.ent_noise.get())
                        self.arduino.set_params(mn, mx, hr, cr, nv)
                    except: pass
                
                line = self.arduino.read_line()
                
                if line and line.startswith("T:"):
                    try:
                        temp_val = float(line.split(":")[1])
                        now = datetime.now()
                        
                        self.root.after(0, lambda t=temp_val: self.safe_config(self.lbl_temp, text=f"{t:.2f} °C"))
                        
                        self.preview_times.append(now)
                        self.preview_temps.append(temp_val)
                        
                        try:
                            current_cycle = self.var_cycle.get()
                            if current_cycle <= 0: current_cycle = 20.0
                            window_seconds = current_cycle * 3
                            if window_seconds < 10: window_seconds = 10.0
                            
                            while self.preview_times:
                                time_diff = (now - self.preview_times[0]).total_seconds()
                                if time_diff > window_seconds:
                                    self.preview_times.pop(0)
                                    self.preview_temps.pop(0)
                                else:
                                    break
                        except: pass
                        
                        with open(self.log_filename, 'a', newline='') as f:
                            csv.writer(f).writerow([now.strftime('%Y-%m-%d %H:%M:%S.%f'), temp_val])
                            
                        if time.time() - last_analysis > 0.5:
                            self.perform_peak_analysis(now, temp_val)
                            last_analysis = time.time()
                    except: pass
            time.sleep(0.05)

    def update_preview_chart(self):
        if not self.temp_monitoring: return 
        
        try:
            cy = self.var_cycle.get()
            win_s = cy * 3 if cy > 0 else 60
            self.safe_config(self.chart_frame, text=f"即時趨勢 (範圍: {win_s:.1f} 秒 / 週期x3)")
        except: pass

        if self.preview_times:
            try:
                self.ax.clear()
                self.ax.plot(self.preview_times, self.preview_temps, color='gray', linewidth=1)
                self.ax.set_title("Live Monitor", fontsize=8)
                self.ax.grid(True, linestyle=':', alpha=0.5)
                self.ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
                self.ax.tick_params(axis='x', rotation=30, labelsize=7)
                self.ax.tick_params(axis='y', labelsize=7)
                self.canvas.draw()
            except: pass
        self.root.after(1000, self.update_preview_chart)

    # --- 峰值分析 ---
    def perform_peak_analysis(self, now, temp):
        threshold = 0.3
        if self.state_seeking_peak:
            if temp > self.local_max: self.local_max = temp
            elif temp < (self.local_max - threshold):
                if self.local_max > -900:
                    record = {'val': self.local_max, 'time': now}
                    self.peak_buffer.append(record)
                    # 保持最近 30 筆紀錄
                    if len(self.peak_buffer) > 30: self.peak_buffer.pop(0)
                    self.root.after(0, self.update_peak_listbox)
                self.state_seeking_peak = False; self.local_min = temp
        else:
            if temp < self.local_min: self.local_min = temp
            elif temp > (self.local_min + threshold):
                self.state_seeking_peak = True; self.local_max = temp

    def update_peak_listbox(self):
        try:
            self.list_peaks.delete(0, tk.END)
            vals = [r['val'] for r in self.peak_buffer]
            
            for i, r in enumerate(self.peak_buffer):
                t_str = r['time'].strftime("%H:%M:%S")
                val = r['val']
                diff_v = 0.0
                
                if i == 0: 
                    msg = f"#{i+1:02d} [{t_str}] {val:.2f}°C"
                else:
                    prev = self.peak_buffer[i-1]
                    diff_v = val - prev['val']
                    diff_t = (r['time'] - prev['time']).total_seconds()
                    sign = "+" if diff_v >= 0 else "-"
                    msg = f"#{i+1:02d} [{t_str}] {val:.2f}°C (Δ{sign}{abs(diff_v):.2f}, {int(diff_t)}s)"
                
                # 先插入文字
                self.list_peaks.insert(tk.END, msg)
                
                # 判斷溫差是否小於 1.0 (從第二筆開始算)，若是則顯示紅色
                color = "red" if (i > 0 and abs(diff_v) < 1.0) else "black"
                self.list_peaks.itemconfig(i, fg=color)

            self.list_peaks.yview(tk.END)
            if len(vals) >= 2:
                self.lbl_peak_diff.config(text=f"Max-Min: {max(vals)-min(vals):.2f} °C")
        except: pass

    def reset_peaks(self):
        self.peak_buffer = []
        self.local_max = -999.0; self.local_min = 999.0; self.state_seeking_peak = True
        self.update_peak_listbox()
        self.safe_config(self.lbl_peak_diff, text="Max-Min: --")

    # --- 控制邏輯 (無變更) ---
    def refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]; self.cmb_ports['values'] = ports; 
        if ports: self.cmb_ports.current(0)
    def update_ui_state(self, is_conn):
        state1 = "disabled" if is_conn else "normal"
        state2 = "normal" if is_conn else "disabled"
        self.btn_conn.config(state=state1); self.btn_sim.config(state=state1)
        self.btn_disc.config(state=state2)
    def connect_real(self):
        self.arduino = SerialManager(); ok, msg = self.arduino.connect(self.cmb_ports.get())
        if ok: self.update_ui_state(True)
        else: messagebox.showerror("Err", msg)
    def connect_sim(self):
        self.arduino = MockSerialManager(); self.arduino.connect("Virtual"); self.update_ui_state(True)
    def disconnect(self):
        if self.arduino: self.arduino.close(); self.arduino = None
        self.is_running = False; self.update_ui_state(False)
    def start_cycle(self):
        self.is_running = True; self.btn_start.config(state="disabled"); self.btn_stop.config(state="normal")
        threading.Thread(target=self.run_relay_logic, daemon=True).start()
    def stop_cycle(self):
        self.is_running = False; self.btn_stop.config(state="disabled")
    def run_relay_logic(self):
        try:
            mode = self.cmb_mode.get(); c_sec = self.var_cycle.get()
            if mode == "觸發模式: 脈衝1秒": t1_ms = 1000 
            else: t1_ms = int(self.var_t1.get() * 1000)
            c_ms = int(c_sec * 1000); t2_ms = c_ms - t1_ms
            if t1_ms >= c_ms: messagebox.showerror("設定錯誤", "T1 必須小於 週期"); self.stop_cycle(); return
            while self.is_running:
                if self.arduino: self.arduino.send_command('A'); self.arduino.send_command('b')
                self.root.after(0, lambda: self.safe_config(self.lbl_status, text="1號 ON (觸發)", fg="#e74c3c"))
                if not self.smart_sleep(t1_ms): break
                if mode == "觸發模式: 脈衝1秒":
                    if self.arduino: self.arduino.send_command('a'); self.arduino.send_command('b')
                    status_text = "等待 (Pulse OFF)"
                else:
                    if self.arduino: self.arduino.send_command('a'); self.arduino.send_command('B')
                    status_text = "2號 ON (交替)"
                self.root.after(0, lambda s=status_text: self.safe_config(self.lbl_status, text=s, fg="#2ecc71"))
                if not self.smart_sleep(t2_ms): break
        except Exception as e: print(f"Logic Error: {e}")
        finally:
            if self.arduino: self.arduino.send_command('a'); self.arduino.send_command('b')
            self.root.after(0, lambda: self.safe_config(self.btn_start, state="normal"))
            self.root.after(0, lambda: self.safe_config(self.lbl_status, text="停止", fg="red"))

    def smart_sleep(self, ms):
        s = time.time()
        while self.is_running and (time.time()-s)*1000 < ms:
            r = (ms - (time.time()-s)*1000)/1000
            self.root.after(0, lambda r=r: self.safe_config(self.lbl_countdown, text=f"{r:.1f} s"))
            time.sleep(0.1)
        return self.is_running
        
    def on_mode_change(self, e=None): self.update_input_state()
    def update_input_state(self):
        if self.cmb_mode.get() == "觸發模式: 脈衝1秒":
            self.ent_t1.config(state="disabled"); self.ent_duty.config(state="disabled")
            self.rb_time.config(state="disabled"); self.rb_duty.config(state="disabled")
            self.var_t1.set(1.0); self.calc_duty()
        else:
            self.rb_time.config(state="normal"); self.rb_duty.config(state="normal")
            if self.var_input_mode.get() == "time":
                self.ent_t1.config(state="normal"); self.ent_duty.config(state="readonly")
                self.calc_duty()
            else:
                self.ent_duty.config(state="normal"); self.ent_t1.config(state="readonly")
                self.calc_t1()
    def on_t1_change(self, *a):
        if self.cmb_mode.get() != "觸發模式: 脈衝1秒" and self.var_input_mode.get() == "time": self.calc_duty()
    def on_duty_change(self, *a):
        if self.cmb_mode.get() != "觸發模式: 脈衝1秒" and self.var_input_mode.get() == "duty": self.calc_t1()
    def on_cycle_change(self, *a):
        if self.cmb_mode.get() == "觸發模式: 脈衝1秒": self.calc_duty()
        elif self.var_input_mode.get() == "time": self.calc_duty()
        else: self.calc_t1()
    def calc_duty(self):
        try:
            t1 = self.var_t1.get(); cycle = self.var_cycle.get()
            if cycle > 0: self.var_duty.set(round((t1/cycle)*100, 2))
        except: pass
    def calc_t1(self):
        try:
            d = self.var_duty.get(); cycle = self.var_cycle.get()
            if cycle > 0: self.var_t1.set(round(cycle*(d/100), 3))
        except: pass

if __name__ == "__main__":
    root = tk.Tk()
    app = MainController(root)
    root.mainloop()