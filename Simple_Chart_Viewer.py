import tkinter as tk
from tkinter import filedialog, messagebox
import csv
from datetime import datetime
import matplotlib.pyplot as plt
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
import matplotlib.dates as mdates
import matplotlib.patches as patches
import os
import numpy as np

class SimpleCSVPlotter:
    def __init__(self, root):
        self.root = root
        self.root.title("簡易 CSV 曲線圖繪製器 (v1.4)")
        self.root.geometry("900x700")

        # 資料儲存
        self.times = []
        self.temps = []

        # 旗標變數
        self.cursor1 = None
        self.cursor2 = None
        self.dragging = None
        
        # [新增] 相對時間控制變數
        self.use_relative = tk.BooleanVar(value=False)
        
        # [新增] 縮放與平移變數
        self.view_min = None
        self.view_max = None
        self.rect_zoom = None
        self.dragging_overview = False
        
        # [V1.1 新增] 繪圖物件參照 (用於優化效能)
        self.ln_main = None

        # 建立 UI
        self.create_widgets()

    def create_widgets(self):
        # 上方控制列
        control_frame = tk.Frame(self.root, pady=10, bg="#f0f0f0")
        control_frame.pack(fill=tk.X)

        btn_load = tk.Button(control_frame, text="📂 選擇 CSV 檔案", command=self.load_csv, font=("Arial", 12), bg="#d6eaf8", relief="groove")
        btn_load.pack(side=tk.LEFT, padx=20)

        # [新增] 相對時間勾選框
        tk.Checkbutton(control_frame, text="相對時間 (0s起)", variable=self.use_relative, command=self.on_mode_change).pack(side=tk.LEFT, padx=5)

        # [新增] 縮放控制按鈕
        f_zoom = tk.Frame(control_frame, bg="#f0f0f0")
        f_zoom.pack(side=tk.LEFT, padx=10)
        tk.Button(f_zoom, text="🔍+", width=3, command=lambda: self.zoom(0.75)).pack(side=tk.LEFT, padx=2)
        tk.Button(f_zoom, text="🔍-", width=3, command=lambda: self.zoom(1.33)).pack(side=tk.LEFT, padx=2)
        tk.Button(f_zoom, text="重置", command=self.reset_view).pack(side=tk.LEFT, padx=2)
        tk.Button(control_frame, text="📷 匯出 PNG", command=self.export_png, bg="#abebc6").pack(side=tk.LEFT, padx=20)

        self.lbl_status = tk.Label(control_frame, text="請載入檔案...", font=("Arial", 10), fg="gray", bg="#f0f0f0")
        self.lbl_status.pack(side=tk.LEFT, padx=10)

        # [新增] 資訊顯示區 (放在底部)
        info_frame = tk.Frame(self.root, bg="#ecf0f1", relief=tk.SUNKEN, bd=2)
        info_frame.pack(side=tk.BOTTOM, fill=tk.X, padx=10, pady=5)

        # 旗標 A 資訊
        f1 = tk.Frame(info_frame, bg="#fadbd8", padx=10, pady=5)
        f1.pack(side=tk.LEFT, expand=True, fill=tk.Y)
        tk.Label(f1, text="🚩 旗標 A (紅)", bg="#fadbd8", font=("bold")).pack()
        self.lbl_a = tk.Label(f1, text="--\n-- °C", bg="#fadbd8", font=("Arial", 10))
        self.lbl_a.pack()

        # 溫差資訊
        f_d = tk.Frame(info_frame, bg="#ffffff", padx=10, pady=5)
        f_d.pack(side=tk.LEFT, expand=True, fill=tk.Y)
        tk.Label(f_d, text="Δ 差異", bg="#ffffff", font=("bold")).pack()
        self.lbl_d = tk.Label(f_d, text="-- °C\n-- s", bg="#ffffff", fg="blue", font=("Arial", 12, "bold"))
        self.lbl_d.pack()

        # 旗標 B 資訊
        f2 = tk.Frame(info_frame, bg="#d5f5e3", padx=10, pady=5)
        f2.pack(side=tk.LEFT, expand=True, fill=tk.Y)
        tk.Label(f2, text="🚩 旗標 B (綠)", bg="#d5f5e3", font=("bold")).pack()
        self.lbl_b = tk.Label(f2, text="--\n-- °C", bg="#d5f5e3", font=("Arial", 10))
        self.lbl_b.pack()

        # 繪圖區域
        # [修改] 改為上下兩個圖表 (主圖表 + 縮圖)
        self.fig = plt.Figure(figsize=(8, 6), dpi=100)
        gs = self.fig.add_gridspec(2, 1, height_ratios=[3, 1], hspace=0.8)
        self.ax = self.fig.add_subplot(gs[0])
        self.ax_overview = self.fig.add_subplot(gs[1])
        
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.root)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # [新增] 綁定滑鼠事件
        self.canvas.mpl_connect('button_press_event', self.on_click)
        self.canvas.mpl_connect('motion_notify_event', self.on_drag)
        self.canvas.mpl_connect('button_release_event', self.on_release)
        self.canvas.mpl_connect('scroll_event', self.on_scroll)

    def load_csv(self):
        file_path = filedialog.askopenfilename(filetypes=[("CSV Files", "*.csv"), ("All Files", "*.*")])
        if not file_path:
            return

        self.times = []
        self.temps = []
        
        # [修正] 載入新檔時，必須重置縮放範圍與游標，否則會殘留上一份檔案的座標
        self.view_min = None
        self.view_max = None
        self.cursor1 = None
        self.cursor2 = None
        
        try:
            with open(file_path, 'r', newline='', encoding='utf-8') as f:
                reader = csv.reader(f)
                # 嘗試讀取標題，如果第一行不是數據
                header = next(reader, None)
                
                for row in reader:
                    if len(row) >= 2:
                        try:
                            # 解析時間格式: 2023-10-27 10:00:00.123456
                            t_str = row[0]
                            val = float(row[1])
                            
                            dt = datetime.strptime(t_str, '%Y-%m-%d %H:%M:%S.%f')
                            self.times.append(dt)
                            self.temps.append(val)
                        except ValueError:
                            continue # 跳過解析失敗的行 (例如空行或格式錯誤)

            if self.times:
                self.lbl_status.config(text=f"已載入: {os.path.basename(file_path)} (共 {len(self.times)} 筆資料)", fg="green")
                self.draw_chart(full_update=True)
            else:
                self.lbl_status.config(text="檔案內容為空或格式不符", fg="red")
                messagebox.showwarning("警告", "無法讀取有效數據，請確認 CSV 格式。")

        except Exception as e:
            self.lbl_status.config(text=f"讀取錯誤: {str(e)}", fg="red")
            messagebox.showerror("錯誤", f"無法開啟檔案:\n{e}")

    def draw_chart(self, full_update=False):
        if not self.times: return

        # [修正] 根據模式決定 X 軸數據 (絕對時間 vs 相對時間)
        if self.use_relative.get():
            start_t = self.times[0]
            # 計算相對秒數
            x_data = [(t - start_t).total_seconds() for t in self.times]
            xlabel = "Relative Time (s)"
        else:
            # 轉換為 Matplotlib 日期數值
            x_data = mdates.date2num(self.times)
            xlabel = "Time"

        # 檢查主線條物件是否有效 (防止意外清除導致錯誤)
        is_main_valid = self.ln_main is not None and self.ln_main in self.ax.lines
        
        # [V1.1] 若為強制更新或繪圖物件失效，則重繪所有元件
        if full_update or not is_main_valid:
            self.ax.clear()
            self.ax_overview.clear()
            
            # 主圖表
            self.ln_main, = self.ax.plot(x_data, self.temps, label="Temperature", color='#2980b9', linewidth=1.5)
            self.ax.set_title("Temperature Trend", fontsize=14)
            self.ax.set_xlabel(xlabel, fontsize=12)
            self.ax.set_ylabel("Temp (°C)", fontsize=12)
            self.ax.grid(True, linestyle='--', alpha=0.6)
            self.ax.legend(loc='upper right')
            self.ax.tick_params(axis='x', labelbottom=True) # 強制顯示主圖表 X 軸標籤
            
            # 縮圖 (Overview)
            self.ax_overview.plot(x_data, self.temps, color='gray', linewidth=1, alpha=0.6)
            self.ax_overview.set_title("Overview", fontsize=10)
            self.ax_overview.grid(True, alpha=0.3)
            # [修正] 隱藏縮圖的坐標數值，但保留刻度與網格
            self.ax_overview.tick_params(axis='both', which='both', labelbottom=False, labelleft=False)
            self.ax_overview.set_xlim(x_data[0], x_data[-1]) # [修正] 鎖定縮圖範圍為數據全域
            
            # 初始化黃色方框
            self.rect_zoom = patches.Rectangle((0,0), 1, 1, linewidth=1, edgecolor='red', facecolor='yellow', alpha=0.3, zorder=5)
            self.ax_overview.add_patch(self.rect_zoom)

        # --- 每次更新都執行的部分 ---

        # 1. 設定主圖表 X 軸範圍
        if self.view_min is None:
            self.view_min = x_data[0]
            self.view_max = x_data[-1]
        self.ax.set_xlim(self.view_min, self.view_max)
        
        # 2. 更新縮圖上的黃色方框位置 (不重畫整個圖)
        y_min, y_max = min(self.temps), max(self.temps)
        y_h = (y_max - y_min) if (y_max - y_min) > 0 else 1.0
        
        if self.rect_zoom:
            self.rect_zoom.set_bounds(self.view_min, y_min - y_h*0.1, self.view_max - self.view_min, y_h * 1.2)

        # 3. 繪製旗標線 (移除舊的，保留主線條)
        for line in list(self.ax.lines):
            if line != self.ln_main: line.remove()

        if self.cursor1: self.ax.axvline(self.cursor1, c='red', ls='--', lw=1.5)
        if self.cursor2: self.ax.axvline(self.cursor2, c='green', ls='--', lw=1.5)

        # 4. 格式化 X 軸
        if full_update or not is_main_valid:
            if not self.use_relative.get():
                self.ax.xaxis.set_major_formatter(mdates.DateFormatter('%H:%M:%S'))
                # [修正] 手動旋轉標籤，避免 autofmt_xdate 隱藏非底部圖表的標籤
                plt.setp(self.ax.get_xticklabels(), rotation=30, ha='right')
            else:
                # 相對時間模式使用一般數值格式
                self.ax.xaxis.set_major_formatter(plt.ScalarFormatter())
                plt.setp(self.ax.get_xticklabels(), rotation=0, ha='center')

        self.canvas.draw()
        self.update_info(x_data) # 傳入正確的 x_data 供查詢

    # [新增] 縮放功能函式
    def zoom(self, factor):
        if self.view_min is None: return
        center = (self.view_min + self.view_max) / 2
        span = (self.view_max - self.view_min) * factor
        self.view_min = center - span / 2
        self.view_max = center + span / 2
        self.draw_chart(full_update=False)

    def reset_view(self):
        self.view_min = None; self.view_max = None
        self.draw_chart(full_update=False)
        
    def on_mode_change(self):
        # 切換相對/絕對時間時，重置視圖並強制重繪
        self.view_min = None; self.view_max = None
        self.draw_chart(full_update=True)

    # [新增] 匯出 PNG 功能
    def export_png(self):
        if not self.times: return
        
        file_path = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG Files", "*.png")])
        if not file_path: return
        
        # 準備要寫在圖片上的資訊文字
        info_str = []
        
        # 取得目前的數據 (處理相對時間)
        if self.use_relative.get():
            start_t = self.times[0]
            x_data = np.array([(t - start_t).total_seconds() for t in self.times])
        else:
            x_data = np.array(mdates.date2num(self.times))
            
        def get_val_str(pos):
            if pos is None: return "N/A", None, None
            idx = (np.abs(x_data - pos)).argmin()
            t = self.times[idx]; v = self.temps[idx]
            return t.strftime('%H:%M:%S'), v, t

        t1_s, v1, t1_obj = get_val_str(self.cursor1)
        t2_s, v2, t2_obj = get_val_str(self.cursor2)
        
        if v1 is not None: info_str.append(f"Flag A: {t1_s}, {v1:.2f}°C")
        if v2 is not None: info_str.append(f"Flag B: {t2_s}, {v2:.2f}°C")
        if v1 is not None and v2 is not None:
            diff = v2 - v1
            dt = abs((t2_obj - t1_obj).total_seconds())
            info_str.append(f"Diff (B-A): {diff:+.2f}°C, Time: {dt:.1f}s")
            
        # 將資訊暫時加到圖表底部
        txt_obj = self.fig.text(0.5, 0.02, " | ".join(info_str), ha='center', fontsize=10, 
                                bbox=dict(boxstyle="round,pad=0.3", fc="white", ec="gray", alpha=0.9))
        try:
            self.fig.savefig(file_path)
            messagebox.showinfo("匯出成功", f"圖片已儲存至:\n{file_path}")
        except Exception as e: messagebox.showerror("匯出失敗", str(e))
        finally: txt_obj.remove(); self.canvas.draw()

    # [恢復] 滑鼠滾輪縮放 (以游標為中心)
    def on_scroll(self, event):
        if event.inaxes != self.ax: return
        
        base_scale = 1.1
        if event.button == 'up': scale_factor = 1 / base_scale # 放大
        elif event.button == 'down': scale_factor = base_scale # 縮小
        else: return

        # 取得目前範圍
        cur_xlim = self.ax.get_xlim()
        cur_range = cur_xlim[1] - cur_xlim[0]
        xdata = event.xdata # 滑鼠位置
        
        # 計算新範圍 (維持滑鼠位置相對不變)
        new_range = cur_range * scale_factor
        new_min = xdata - (xdata - cur_xlim[0]) * scale_factor
        new_max = new_min + new_range
        
        self.view_min = new_min; self.view_max = new_max
        self.draw_chart(full_update=False)

    # [新增] 滑鼠互動與數值更新邏輯
    def on_click(self, event):
        # 檢查是否點擊縮圖的方框 (拖曳視窗)
        if event.inaxes == self.ax_overview and self.rect_zoom:
            x = event.xdata
            rx, ry, rw, rh = self.rect_zoom.get_bbox().bounds
            if rx <= x <= rx+rw:
                self.dragging_overview = True
                self.drag_start_x = x
                self.drag_start_view_min = self.view_min
                return

        if event.inaxes != self.ax: return
        # 左鍵點擊設定或拖曳旗標
        if not self.cursor1: self.cursor1 = event.xdata; self.dragging = 1
        elif not self.cursor2: self.cursor2 = event.xdata; self.dragging = 2
        else:
            # 判斷點擊位置離哪個旗標比較近
            d1 = abs(event.xdata - self.cursor1)
            d2 = abs(event.xdata - self.cursor2)
            if d1 < d2: self.dragging = 1; self.cursor1 = event.xdata
            else: self.dragging = 2; self.cursor2 = event.xdata
        self.draw_chart(full_update=False)

    def on_drag(self, event):
        # 處理縮圖拖曳
        if self.dragging_overview and event.xdata:
            dx = event.xdata - self.drag_start_x
            span = self.view_max - self.view_min
            self.view_min = self.drag_start_view_min + dx
            self.view_max = self.view_min + span
            self.draw_chart(full_update=False)
            return

        if self.dragging and event.xdata:
            if self.dragging == 1: self.cursor1 = event.xdata
            else: self.cursor2 = event.xdata
            self.draw_chart(full_update=False)

    def on_release(self, event):
        self.dragging = None
        self.dragging_overview = False

    def update_info(self, current_x_data=None):
        if not self.times: return
        
        # 使用傳入的 x_data (已處理過相對/絕對時間) 或重新計算
        times_num = np.array(current_x_data) if current_x_data is not None else np.array(mdates.date2num(self.times))
        
        def get_val(pos):
            if pos is None: return None, None
            idx = (np.abs(times_num - pos)).argmin()
            return self.times[idx], self.temps[idx]

        t1, v1 = get_val(self.cursor1)
        t2, v2 = get_val(self.cursor2)

        if v1 is not None: self.lbl_a.config(text=f"{t1.strftime('%H:%M:%S')}\n{v1:.2f} °C")
        else: self.lbl_a.config(text="--\n--")

        if v2 is not None: self.lbl_b.config(text=f"{t2.strftime('%H:%M:%S')}\n{v2:.2f} °C")
        else: self.lbl_b.config(text="--\n--")

        if v1 is not None and v2 is not None:
            dt = abs((t2 - t1).total_seconds())
            self.lbl_d.config(text=f"B - A: {v2 - v1:+.2f} °C\nTime Δ: {dt:.1f} s")
        else:
            self.lbl_d.config(text="-- °C\n-- s")

if __name__ == "__main__":
    root = tk.Tk()
    app = SimpleCSVPlotter(root)
    root.mainloop()
