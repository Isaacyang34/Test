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
import numpy as np
import random

matplotlib.use("TkAgg")

# ==========================================
# 1. 通訊與模擬類別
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
# 2. GUI 應用程式 (V20 - 讀寫分離架構)
# ==========================================
class RelayApp:
    def __init__(self, root):
        self.root = root
        self.root.title("S6-DUTY Final v20 (File Read Mode)")
        self.root.geometry("680x950") 
        
        self.arduino = None
        self.is_running = False
        self.temp_monitoring = True
        
        # ★★★ 重大改變：記憶體不存完整歷史，只存給峰值計算用的緩衝區 ★★★
        self.analysis_buffer = [] 
        
        # ★★★ 圖表專用資料快取 (從檔案讀來的) ★★★
        self.plot_times = []
        self.plot_temps = []
        
        self.log_filename = f"Log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        self.init_csv()

        # --- 控制變數 ---
        self.var_cycle = tk.DoubleVar(value=20.0)
        self.var_t1 = tk.DoubleVar(value=10.0)
        self.var_duty = tk.DoubleVar(value=50.0)
        self.var_input_mode = tk.StringVar(value="time") 
        self.chart_paused = False
        self.var_refresh_rate = tk.IntVar(value=1000) 
        
        self.var_t1.trace_add("write", self.on_t1_change)
        self.var_duty.trace_add("write", self.on_duty_change)
        self.var_cycle.trace_add("write", self.on_cycle_change)

        self.peak_list = []; self.local_max = -999.0; self.local_min = 999.0; self.state_seeking_peak = True 

        # 圖表物件
        self.chart_window = None; self.btn_chart_pause = None
        self.cursor1_pos = None; self.cursor2_pos = None
        self.dragging_cursor = None; self.use_relative_time = tk.BooleanVar(value=False)

        self.setup_main_ui()
        self.thread_temp = threading.Thread(target=self.simulation_loop, daemon=True)
        self.thread_temp.start()
        
        # 啟動圖表更新 Loop
        self.root.after(1000, self.chart_timer_loop)

        self.open_chart_window()
        self.update_ui_state(is_connected=False)
        self.update_input_state()

    def setup_main_ui(self):
        main_frame = tk.Frame(self.root)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # 1. 連線控制
        frame_conn = tk.LabelFrame(main_frame, text="連線與視窗控制", padx=10, pady=5)
        frame_conn.pack(fill=tk.X, pady=5)
        f_c1 = tk.Frame(frame_conn); f_c1.pack(fill=tk.X, pady=2)
        tk.Label(f_c1, text="COM:").pack(side=tk.LEFT)
        self.cmb_ports = ttk.Combobox(f_c1, width=8); self.refresh_ports()
        self.cmb_ports.pack(side=tk.LEFT, padx=5)
        tk.Button(f_c1, text="⟳", command=self.refresh_ports, width=2).pack(side=tk.LEFT)
        self.btn_connect = tk.Button(f_c1, text="連線", command=self.connect_real); self.btn_connect.pack(side=tk.LEFT, padx=5)
        self.btn_sim = tk.Button(f_c1, text="模擬", command=self.connect_sim); self.btn_sim.pack(side=tk.LEFT, padx=2)
        self.btn_disconnect = tk.Button(f_c1, text="斷開", command=self.disconnect_device); self.btn_disconnect.pack(side=tk.LEFT, padx=5)
        
        self.btn_open_chart = tk.Button(f_c1, text="📈 開啟圖表", command=self.open_chart_window, bg="#d6eaf8", fg="blue", font=("bold"))
        self.btn_open_chart.pack(side=tk.RIGHT, padx=5)

        # 模擬參數
        f_sim_set = tk.Frame(frame_conn, pady=5, bg="#fffbe7", relief=tk.RIDGE, bd=1)
        f_sim_set.pack(fill=tk.X, pady=5)
        
        f_r1 = tk.Frame(f_sim_set, bg="#fffbe7"); f_r1.pack(fill=tk.X, padx=5, pady=2)
        tk.Label(f_r1, text="[模擬] 範圍:", bg="#fffbe7").pack(side=tk.LEFT)
        self.ent_sim_min = tk.Entry(f_r1, width=4); self.ent_sim_min.insert(0, "20"); self.ent_sim_min.pack(side=tk.LEFT)
        tk.Label(f_r1, text="~", bg="#fffbe7").pack(side=tk.LEFT)
        self.ent_sim_max = tk.Entry(f_r1, width=4); self.ent_sim_max.insert(0, "150"); self.ent_sim_max.pack(side=tk.LEFT)
        
        f_r2 = tk.Frame(f_sim_set, bg="#fffbe7"); f_r2.pack(fill=tk.X, padx=5, pady=2)
        tk.Label(f_r2, text="升速:", bg="#fffbe7", fg="#c0392b").pack(side=tk.LEFT)
        self.ent_sim_heat = tk.Entry(f_r2, width=4); self.ent_sim_heat.insert(0, "0.2"); self.ent_sim_heat.pack(side=tk.LEFT, padx=(0,5))
        tk.Label(f_r2, text="降速:", bg="#fffbe7", fg="#27ae60").pack(side=tk.LEFT)
        self.ent_sim_cool = tk.Entry(f_r2, width=4); self.ent_sim_cool.insert(0, "0.15"); self.ent_sim_cool.pack(side=tk.LEFT, padx=(0,15))
        tk.Label(f_r2, text="雜訊(±):", bg="#fffbe7", fg="blue").pack(side=tk.LEFT)
        self.ent_sim_noise = tk.Entry(f_r2, width=4); self.ent_sim_noise.insert(0, "0.2"); self.ent_sim_noise.pack(side=tk.LEFT)

        # 2. 即時溫度
        tk.Label(main_frame, text="即時溫度", font=("Arial", 12)).pack(pady=(10,0))
        self.lbl_temp = tk.Label(main_frame, text="--.- °C", font=("Arial", 48, "bold"), fg="#2980b9")
        self.lbl_temp.pack()

        # 3. 峰值列表
        frame_analysis = tk.LabelFrame(main_frame, text="連續峰值紀錄 (Cycle Peaks)", padx=10, pady=5)
        frame_analysis.pack(fill=tk.X, pady=10)
        self.btn_reset_max = tk.Button(frame_analysis, text="↺ 清除峰值紀錄", command=self.reset_analysis, bg="#d6eaf8", font=("Arial", 9))
        self.btn_reset_max.pack(anchor="w", padx=5, pady=5)
        f_peaks = tk.Frame(frame_analysis); f_peaks.pack(fill=tk.X, pady=2)
        self.list_peaks = tk.Listbox(f_peaks, height=8, font=("Courier", 9)) 
        self.list_peaks.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5)
        sb_y = tk.Scrollbar(f_peaks, orient="vertical", command=self.list_peaks.yview)
        sb_y.pack(side=tk.RIGHT, fill=tk.Y)
        self.list_peaks.config(yscrollcommand=sb_y.set)
        self.lbl_peak_diff = tk.Label(frame_analysis, text="峰值絕對差 (Max-Min): --", font=("Arial", 11, "bold"), fg="#e67e22")
        self.lbl_peak_diff.pack(anchor="w", padx=5)

        # 4. 控制區
        frame_ctrl = tk.LabelFrame(main_frame, text="繼電器控制參數", padx=10, pady=5)
        frame_ctrl.pack(fill=tk.X, pady=10)
        
        self.cmb_mode = ttk.Combobox(frame_ctrl, values=["連動交替: 常開", "觸發模式: 脈衝1秒"], state="readonly")
        self.cmb_mode.current(0); self.cmb_mode.pack(pady=5)
        self.cmb_mode.bind("<<ComboboxSelected>>", self.on_mode_change)

        f_row1 = tk.Frame(frame_ctrl); f_row1.pack(fill=tk.X, pady=2)
        tk.Label(f_row1, text="總週期 (Cycle):", width=12, anchor='e').pack(side=tk.LEFT)
        self.ent_cycle = tk.Entry(f_row1, textvariable=self.var_cycle, width=8)
        self.ent_cycle.pack(side=tk.LEFT, padx=5)
        tk.Label(f_row1, text="秒 (s)").pack(side=tk.LEFT)

        f_rb = tk.Frame(frame_ctrl, pady=5); f_rb.pack(fill=tk.X)
        tk.Label(f_rb, text="輸入方式:", width=12, anchor='e').pack(side=tk.LEFT)
        self.rb_time = tk.Radiobutton(f_rb, text="輸入時間 (T1)", variable=self.var_input_mode, value="time", command=self.update_input_state)
        self.rb_time.pack(side=tk.LEFT, padx=5)
        self.rb_duty = tk.Radiobutton(f_rb, text="輸入佔比 (Duty)", variable=self.var_input_mode, value="duty", command=self.update_input_state)
        self.rb_duty.pack(side=tk.LEFT, padx=5)

        f_row2 = tk.Frame(frame_ctrl); f_row2.pack(fill=tk.X, pady=5)
        tk.Label(f_row2, text="T1:", width=12, anchor='e').pack(side=tk.LEFT)
        self.ent_t1 = tk.Entry(f_row2, textvariable=self.var_t1, width=8)
        self.ent_t1.pack(side=tk.LEFT, padx=5)
        tk.Label(f_row2, text="秒 (s)").pack(side=tk.LEFT, padx=(0,15))
        tk.Label(f_row2, text="Duty:").pack(side=tk.LEFT)
        self.ent_duty = tk.Entry(f_row2, textvariable=self.var_duty, width=8)
        self.ent_duty.pack(side=tk.LEFT, padx=5)
        tk.Label(f_row2, text="%").pack(side=tk.LEFT)

        self.btn_start = tk.Button(frame_ctrl, text="開始運作", command=self.start_cycle, bg="#ddffdd", state=tk.DISABLED); self.btn_start.pack(fill=tk.X, pady=2)
        self.btn_stop = tk.Button(frame_ctrl, text="停止", command=self.stop_cycle, bg="#ffdddd", state=tk.DISABLED); self.btn_stop.pack(fill=tk.X, pady=2)
        self.lbl_countdown = tk.Label(frame_ctrl, text="--.- s", font=("Arial", 14, "bold"), fg="#e67e22"); self.lbl_countdown.pack()
        self.lbl_status = tk.Label(frame_ctrl, text="未連線", fg="red"); self.lbl_status.pack()

    # --- ★★★ V20 核心修改：圖表 Timer ★★★ ---
    def chart_timer_loop(self):
        """ 這是圖表專用的心跳 """
        
        # 1. 取得使用者設定的刷新率
        try:
            rate = self.var_refresh_rate.get()
            if rate < 100: rate = 100 
        except: rate = 1000

        # 2. 如果沒暫停，且沒有在拖曳，才讀檔+重繪
        if self.chart_window is not None and not self.chart_paused and not self.dragging_cursor:
            self.load_data_from_csv() # 讀取檔案
            self.draw_chart()         # 更新畫面

        self.root.after(rate, self.chart_timer_loop)

    def load_data_from_csv(self):
        """ 從 CSV 檔案讀取數據到快取 """
        if not os.path.exists(self.log_filename): return
        
        temp_times = []
        temp_vals = []
        
        try:
            with open(self.log_filename, 'r', newline='') as f:
                reader = csv.reader(f)
                next(reader, None) # 跳過標題
                for row in reader:
                    if len(row) >= 2:
                        try:
                            # 解析時間格式
                            dt = datetime.strptime(row[0], '%Y-%m-%d %H:%M:%S.%f')
                            val = float(row[1])
                            temp_times.append(dt)
                            temp_vals.append(val)
                        except: pass
        except:
            # 檔案可能被寫入鎖定，這次先跳過
            return

        # 更新快取
        self.plot_times = temp_times
        self.plot_temps = temp_vals

    def draw_chart(self):
        """ 僅使用快取資料繪圖，不讀檔 """
        if self.chart_window is None or not hasattr(self, 'canvas') or not self.plot_times: return
        
        # 清除舊圖
        self.ax.clear()
        
        # 準備 X 軸數據
        if self.use_relative_time.get(): 
            start_t = self.plot_times[0]
            x_data = [(t - start_t).total_seconds() for t in self.plot_times]
            xlabel = "Relative Time (s)"
        else: 
            x_data = mdates.date2num(self.plot_times)
            xlabel = "Time"
            
        # 繪圖
        self.ax.plot(x_data, self.plot_temps, '-', color='#2980b9', linewidth=1.5)
        self.ax.set_xlabel(xlabel)
        self.ax.set_ylabel("Temp (°C)")
        self.ax.grid(True, linestyle='--', alpha=0.6)
        
        # 格式化 X 軸
        if not self.use_relative_time.get(): 
            self.ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
            self.fig.autofmt_xdate()
            
        # 畫游標線
        if self.cursor1_pos: self.ax.axvline(self.cursor1_pos, c='red', ls='--', lw=2)
        if self.cursor2_pos: self.ax.axvline(self.cursor2_pos, c='green', ls='--', lw=2)
        
        self.canvas.draw()
        self.update_cursor_info()

    def toggle_chart_pause(self):
        self.chart_paused = not self.chart_paused
        
        if self.btn_chart_pause:
            if self.chart_paused:
                self.btn_chart_pause.config(text="▶ 繼續圖表", bg="#abebc6")
            else:
                self.btn_chart_pause.config(text="⏸ 暫停圖表", bg="#fcf3cf")
                # 恢復時，立即讀取並重繪一次
                self.load_data_from_csv()
                self.draw_chart()

    # --- 模擬執行緒 (只負責寫檔，不更新圖表資料) ---
    def simulation_loop(self):
        last_analysis = time.time()
        while self.temp_monitoring:
            if self.arduino:
                if isinstance(self.arduino, MockSerialManager):
                    try:
                        mn = float(self.ent_sim_min.get()); mx = float(self.ent_sim_max.get())
                        h_r = float(self.ent_sim_heat.get()); c_r = float(self.ent_sim_cool.get())
                        n_val = float(self.ent_sim_noise.get())
                        self.arduino.set_params(mn, mx, h_r, c_r, n_val)
                    except: pass
                
                line = self.arduino.read_line()
                
                if line and line.startswith("T:"):
                    try:
                        temp_val = float(line.split(":")[1])
                        now = datetime.now()
                        
                        # 1. 只更新 UI 的數字
                        self.root.after(0, lambda t=temp_val: self.lbl_temp.config(text=f"{t} °C"))
                        
                        # 2. 存入峰值分析用的緩衝區
                        self.analysis_buffer.append((now, temp_val))
                        # 避免緩衝區無限長大，只留最後一筆給 analysis 用即可 (V20 優化)
                        if len(self.analysis_buffer) > 10: self.analysis_buffer.pop(0)

                        # 3. 寫入 CSV
                        with open(self.log_filename, 'a', newline='') as f:
                            csv.writer(f).writerow([now.strftime('%Y-%m-%d %H:%M:%S.%f'), temp_val])

                        # 4. 峰值分析
                        if time.time() - last_analysis > 1.0: 
                            self.perform_analysis()
                            last_analysis = time.time()
                    except: pass
            time.sleep(0.05)

    # ... (控制邏輯、Input State 保持不變) ...
    def on_mode_change(self, event=None): self.update_input_state()
    def update_input_state(self):
        main_mode = self.cmb_mode.get(); input_type = self.var_input_mode.get()
        if main_mode == "觸發模式: 脈衝1秒":
            self.ent_t1.config(state="disabled"); self.ent_duty.config(state="disabled")
            self.rb_time.config(state="disabled"); self.rb_duty.config(state="disabled")
            self.var_t1.set(1.0); self.calculate_duty_from_t1()
        else:
            self.rb_time.config(state="normal"); self.rb_duty.config(state="normal")
            if input_type == "time":
                self.ent_t1.config(state="normal", bg="white"); self.ent_duty.config(state="readonly", bg="#f0f0f0")
                self.calculate_duty_from_t1()
            else:
                self.ent_duty.config(state="normal", bg="white"); self.ent_t1.config(state="readonly", bg="#f0f0f0")
                self.calculate_t1_from_duty()
    def on_t1_change(self, *args):
        if self.cmb_mode.get() != "觸發模式: 脈衝1秒" and self.var_input_mode.get() == "time": self.calculate_duty_from_t1()
    def on_duty_change(self, *args):
        if self.cmb_mode.get() != "觸發模式: 脈衝1秒" and self.var_input_mode.get() == "duty": self.calculate_t1_from_duty()
    def on_cycle_change(self, *args):
        if self.cmb_mode.get() == "觸發模式: 脈衝1秒": self.calculate_duty_from_t1()
        elif self.var_input_mode.get() == "time": self.calculate_duty_from_t1()
        else: self.calculate_t1_from_duty()
    def calculate_duty_from_t1(self):
        try:
            t1 = self.var_t1.get(); cycle = self.var_cycle.get()
            if cycle > 0: self.var_duty.set(round((t1 / cycle) * 100, 2))
        except: pass
    def calculate_t1_from_duty(self):
        try:
            duty = self.var_duty.get(); cycle = self.var_cycle.get()
            if cycle > 0: self.var_t1.set(round(cycle * (duty / 100), 3))
        except: pass
    
    # 峰值邏輯 (改用 analysis_buffer)
    def reset_analysis(self):
        self.peak_list = []; self.local_max = -999.0; self.local_min = 999.0; self.state_seeking_peak = True
        self.list_peaks.delete(0, tk.END); self.lbl_peak_diff.config(text="峰值絕對差 (Max-Min): --")
    def perform_analysis(self):
        if not self.analysis_buffer: return
        try:
            curr_time, curr_temp = self.analysis_buffer[-1]; threshold = 0.3 
            if self.state_seeking_peak: 
                if curr_temp > self.local_max: self.local_max = curr_temp
                elif curr_temp < (self.local_max - threshold):
                    if self.local_max > -900: 
                        record = {'val': self.local_max, 'time': curr_time}
                        self.peak_list.append(record)
                        if len(self.peak_list) > 12: self.peak_list.pop(0)
                        self.root.after(0, self.update_peak_listbox)
                    self.state_seeking_peak = False; self.local_min = curr_temp
            else: 
                if curr_temp < self.local_min: self.local_min = curr_temp
                elif curr_temp > (self.local_min + threshold): self.state_seeking_peak = True; self.local_max = curr_temp
        except Exception as e: print(f"Analysis error: {e}")
    def update_peak_listbox(self):
        self.list_peaks.delete(0, tk.END)
        vals = [r['val'] for r in self.peak_list]
        for i, record in enumerate(self.peak_list):
            val = record['val']; t_obj = record['time']; t_str = t_obj.strftime("%H:%M:%S")
            if i == 0:
                display_str = f"#{i+1:02d} [{t_str}] {val:.2f}°C"
            else:
                prev_record = self.peak_list[i-1]
                val_diff = val - prev_record['val']
                time_diff = (t_obj - prev_record['time']).total_seconds()
                sign = "+" if val_diff >= 0 else "-"
                display_str = f"#{i+1:02d} [{t_str}] {val:.2f}°C (Δ{sign}{abs(val_diff):.2f}, {int(time_diff)}s)"
            self.list_peaks.insert(tk.END, display_str)
        self.list_peaks.yview(tk.END)
        if len(vals) >= 2:
            abs_diff = max(vals) - min(vals)
            self.lbl_peak_diff.config(text=f"峰值絕對差 (Max-Min): {abs_diff:.2f} °C")
        else:
            self.lbl_peak_diff.config(text="峰值絕對差 (Max-Min): --")

    # ... (連線相關) ...
    def init_csv(self):
        try:
            with open(self.log_filename, 'w', newline='') as f: csv.writer(f).writerow(["Timestamp", "Temp"])
        except: pass
    def refresh_ports(self):
        ports = [p.device for p in serial.tools.list_ports.comports()]; self.cmb_ports['values'] = ports; 
        if ports: self.cmb_ports.current(0)
    def update_ui_state(self, is_connected):
        if is_connected:
            self.btn_connect.config(state=tk.DISABLED, bg="#f0f0f0"); self.btn_sim.config(state=tk.DISABLED, bg="#f0f0f0")
            self.btn_disconnect.config(state=tk.NORMAL, bg="#ffdddd"); self.btn_start.config(state=tk.NORMAL)
        else:
            self.btn_connect.config(state=tk.NORMAL, bg="#ecf0f1"); self.btn_sim.config(state=tk.NORMAL, bg="#f9e79f")
            self.btn_disconnect.config(state=tk.DISABLED, bg="#f0f0f0"); self.btn_start.config(state=tk.DISABLED); self.btn_stop.config(state=tk.DISABLED)
    def connect_real(self):
        port = self.cmb_ports.get(); 
        if not port: return
        self.arduino = SerialManager(); s, m = self.arduino.connect(port)
        if s: self.lbl_status.config(text=f"已連線: {port}", fg="green"); self.update_ui_state(True)
        else: messagebox.showerror("錯誤", m)
    def connect_sim(self):
        self.arduino = MockSerialManager(); s, m = self.arduino.connect("Virtual")
        if s: self.lbl_status.config(text="模擬模式 (Mock)", fg="green"); self.update_ui_state(True)
    def disconnect_device(self):
        self.is_running = False 
        if self.arduino: self.arduino.close(); self.arduino = None
        self.lbl_status.config(text="已斷開", fg="gray"); self.update_ui_state(False)
    def start_cycle(self):
        self.is_running = True; self.btn_start.config(state=tk.DISABLED); self.btn_stop.config(state=tk.NORMAL); self.btn_disconnect.config(state=tk.DISABLED)
        threading.Thread(target=self.run_logic, daemon=True).start()
    def stop_cycle(self): self.is_running = False; self.btn_disconnect.config(state=tk.NORMAL)
    def run_logic(self):
        try:
            mode = self.cmb_mode.get(); c_sec = self.var_cycle.get()
            if mode == "觸發模式: 脈衝1秒": t1_ms = 1000 
            else: t1_ms = int(self.var_t1.get() * 1000)
            c_ms = int(c_sec * 1000); t2_ms = c_ms - t1_ms
            if t1_ms >= c_ms: messagebox.showerror("設定錯誤", "T1 (ON時間) 必須小於 週期時間"); self.stop_cycle(); return
            while self.is_running:
                if self.arduino: self.arduino.send_command('A'); self.arduino.send_command('b')
                self.root.after(0, lambda: self.lbl_status.config(text="1號 ON (觸發)", fg="#e74c3c"))
                if not self.smart_sleep(t1_ms): break
                if mode == "觸發模式: 脈衝1秒":
                    if self.arduino: self.arduino.send_command('a'); self.arduino.send_command('b')
                    status_text = "等待 (Pulse OFF)"
                else:
                    if self.arduino: self.arduino.send_command('a'); self.arduino.send_command('B')
                    status_text = "2號 ON (交替)"
                self.root.after(0, lambda s=status_text: self.lbl_status.config(text=s, fg="#2ecc71"))
                if not self.smart_sleep(t2_ms): break
        except Exception as e: print(f"Logic Error: {e}")
        finally:
            if self.arduino: self.arduino.send_command('a'); self.arduino.send_command('b')
            self.root.after(0, lambda: self.btn_start.config(state=tk.NORMAL))
            self.root.after(0, lambda: self.lbl_status.config(text="停止", fg="red"))
    def smart_sleep(self, ms):
        s = time.time()
        while self.is_running and (time.time()-s)*1000 < ms:
            r = (ms - (time.time()-s)*1000)/1000
            self.root.after(0, lambda: self.lbl_countdown.config(text=f"{r:.1f} s")); time.sleep(0.1)
        return self.is_running

    # --- 圖表視窗與繪圖邏輯 ---
    def open_chart_window(self):
        if self.chart_window is not None:
            try: self.chart_window.lift(); self.chart_window.focus_force()
            except: self.chart_window = None; self.open_chart_window(); return
        self.chart_paused = False # 每次開啟重置為 Live
        self.chart_window = tk.Toplevel(self.root); self.chart_window.title("溫度趨勢圖"); self.chart_window.geometry("900x700")
        self.chart_window.protocol("WM_DELETE_WINDOW", self.on_chart_closing)
        self.create_chart_widgets(self.chart_window)
        self.update_plot() # 初始繪圖
        
    def on_chart_closing(self):
        if self.chart_window: self.chart_window.destroy(); self.chart_window = None; self.btn_chart_pause = None
        
    def create_chart_widgets(self, parent):
        ctrl_frame = tk.Frame(parent); ctrl_frame.pack(fill=tk.X, padx=10, pady=5)
        
        # 暫停按鈕
        self.btn_chart_pause = tk.Button(ctrl_frame, text="⏸ 暫停圖表", command=self.toggle_chart_pause, bg="#fcf3cf")
        self.btn_chart_pause.pack(side=tk.LEFT, padx=5)
        
        tk.Label(ctrl_frame, text="刷新(ms):").pack(side=tk.LEFT)
        self.ent_refresh = tk.Entry(ctrl_frame, textvariable=self.var_refresh_rate, width=5)
        self.ent_refresh.pack(side=tk.LEFT, padx=5)
        
        tk.Checkbutton(ctrl_frame, text="相對時間 (0s開始)", variable=self.use_relative_time, command=self.update_plot).pack(side=tk.LEFT, padx=10)
        tk.Button(ctrl_frame, text="清除游標/重置視野", command=self.reset_chart_view).pack(side=tk.RIGHT)
        
        self.fig, self.ax = plt.subplots(figsize=(8, 5), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=parent)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        info_frame = tk.Frame(parent, bg="#ecf0f1", relief=tk.SUNKEN, bd=2); info_frame.pack(fill=tk.X, padx=10, pady=10)
        
        f1 = tk.Frame(info_frame, bg="#fadbd8", padx=10, pady=5); f1.pack(side=tk.LEFT, expand=True, fill=tk.Y)
        tk.Label(f1, text="🚩 旗標 A (紅)", fg="#c0392b", bg="#fadbd8", font=("Arial", 12, "bold")).pack()
        self.lbl_c1_time = tk.Label(f1, text="--:--:--", bg="#fadbd8", font=("Arial", 11)); self.lbl_c1_time.pack()
        self.lbl_c1_val = tk.Label(f1, text="-- °C", bg="#fadbd8", font=("Arial", 20, "bold"), fg="#c0392b"); self.lbl_c1_val.pack()
        
        f_diff = tk.Frame(info_frame, bg="#ecf0f1", padx=10, pady=5); f_diff.pack(side=tk.LEFT, expand=True, fill=tk.Y)
        tk.Label(f_diff, text="Δ 區間分析", font=("Arial", 11, "bold"), bg="#ecf0f1").pack()
        self.lbl_diff_time = tk.Label(f_diff, text="-- s", bg="#ecf0f1", font=("Arial", 12)); self.lbl_diff_time.pack()
        self.lbl_diff_val_chart = tk.Label(f_diff, text="-- °C", bg="#ecf0f1", font=("Arial", 18, "bold"), fg="blue"); self.lbl_diff_val_chart.pack()
        
        f2 = tk.Frame(info_frame, bg="#d5f5e3", padx=10, pady=5); f2.pack(side=tk.LEFT, expand=True, fill=tk.Y)
        tk.Label(f2, text="🚩 旗標 B (綠)", fg="#1e8449", bg="#d5f5e3", font=("Arial", 12, "bold")).pack()
        self.lbl_c2_time = tk.Label(f2, text="--:--:--", bg="#d5f5e3", font=("Arial", 11)); self.lbl_c2_time.pack()
        self.lbl_c2_val = tk.Label(f2, text="-- °C", bg="#d5f5e3", font=("Arial", 20, "bold"), fg="#1e8449"); self.lbl_c2_val.pack()
        
        self.canvas.mpl_connect('button_press_event', self.on_click)
        self.canvas.mpl_connect('motion_notify_event', self.on_drag)
        self.canvas.mpl_connect('button_release_event', self.on_release)

    def update_plot(self):
        if self.chart_window is None or not hasattr(self, 'canvas') or not self.plot_times: return
        
        # 使用快取的數據繪圖
        if self.use_relative_time.get(): 
            start_t = self.plot_times[0]
            x_data = [(t - start_t).total_seconds() for t in self.plot_times]
            xlabel = "Relative Time (s)"
        else: 
            x_data = mdates.date2num(self.plot_times)
            xlabel = "Time"
            
        self.ax.clear()
        self.ax.plot(x_data, self.plot_temps, '-', color='#2980b9', linewidth=1.5)
        self.ax.set_xlabel(xlabel); self.ax.set_ylabel("Temp (°C)")
        self.ax.grid(True, linestyle='--', alpha=0.6)
        
        if not self.use_relative_time.get(): 
            self.ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
            self.fig.autofmt_xdate()
            
        if self.cursor1_pos: self.ax.axvline(self.cursor1_pos, c='red', ls='--', lw=2)
        if self.cursor2_pos: self.ax.axvline(self.cursor2_pos, c='green', ls='--', lw=2)
        
        self.canvas.draw()
        self.update_cursor_info()

    def on_click(self, e):
        if e.inaxes != self.ax or e.xdata is None: return
        if not self.cursor1_pos: self.cursor1_pos = e.xdata; self.dragging_cursor = 1
        elif not self.cursor2_pos: self.cursor2_pos = e.xdata; self.dragging_cursor = 2
        else: self.dragging_cursor = 1 if abs(e.xdata-self.cursor1_pos) < abs(e.xdata-self.cursor2_pos) else 2; setattr(self, f"cursor{self.dragging_cursor}_pos", e.xdata)
        # 拖曳時，不讀檔，直接重繪 (極速)
        self.draw_chart()

    def on_drag(self, e):
        if self.dragging_cursor and e.xdata: 
            setattr(self, f"cursor{self.dragging_cursor}_pos", e.xdata)
            # 拖曳時，不讀檔，直接重繪 (極速)
            self.draw_chart()

    def on_release(self, e): self.dragging_cursor = None
    def reset_chart_view(self): self.cursor1_pos = None; self.cursor2_pos = None; self.draw_chart()
    
    def update_cursor_info(self):
        if not self.plot_times or not self.chart_window: return
        
        if self.use_relative_time.get(): 
            start_t = self.plot_times[0]
            x_data = np.array([(t - start_t).total_seconds() for t in self.plot_times])
        else: x_data = np.array(mdates.date2num(self.plot_times))
            
        def get_v(p):
            if p is None: return None, None
            idx = (np.abs(x_data-p)).argmin(); return self.plot_times[idx], self.plot_temps[idx]
            
        t1, v1 = get_v(self.cursor1_pos); t2, v2 = get_v(self.cursor2_pos)
        
        if v1: 
            self.lbl_c1_time.config(text=t1.strftime('%H:%M:%S'))
            self.lbl_c1_val.config(text=f"{v1:.2f} °C")
        else:
            self.lbl_c1_val.config(text="-- °C")
            
        if v2: 
            self.lbl_c2_time.config(text=t2.strftime('%H:%M:%S'))
            self.lbl_c2_val.config(text=f"{v2:.2f} °C")
        else:
            self.lbl_c2_val.config(text="-- °C")
            
        if v1 and v2:
            dt = abs((t2-t1).total_seconds()); m,s = divmod(dt,60); h,m = divmod(m,60)
            self.lbl_diff_time.config(text=f"{int(h):02}:{int(m):02}:{int(s):02}")
            self.lbl_diff_val_chart.config(text=f"{v2-v1:+.2f} °C")

if __name__ == "__main__":
    root = tk.Tk()
    app = RelayApp(root)
    root.protocol("WM_DELETE_WINDOW", lambda: os._exit(0))
    root.mainloop()