#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <esp_now.h>
#include <WiFi.h>

// --- 硬體定義 ---
#define SCREEN_WIDTH 72
#define SCREEN_HEIGHT 40
#define OLED_SDA 5
#define OLED_SCL 6
#define ADC_PIN 0        // GPIO 0 (A0)
#define SENSOR_COUNT 5
const int sensorPins[SENSOR_COUNT] = {0, 1, 2, 3, 4}; // ADC Pins
#define SERIES_RESISTOR 2200.0 // 分壓電阻 2.2k

// --- OLED 設定 ---
// 雖然是 72x40，但通常控制器 buffer 較大，這裡使用標準初始化方式
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);

// --- ESP-NOW 資料結構 ---
typedef struct struct_message {
    float temperature;
    float temps[SENSOR_COUNT];
    int deviceId;
} struct_message;

struct_message myData;
esp_now_peer_info_t peerInfo;

// 廣播地址 (發送給所有監聽的設備)
uint8_t broadcastAddress[] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

// --- KTY84-130 溫度計算 (查表法與線性插值) ---
// KTY84-130 典型阻值表 (Ohm)
// Temp: 增加密度以減少線性插值誤差 (Datasheet Values)
const float temp_table[] = { 
  -40, -20, 0, 20, 25, 40, 60, 80, 
  100, 120, 140, 150, 160, 180, 200, 220, 
  240, 250, 260, 280, 300 
};
const float res_table[]  = { 
  359, 424, 498, 581, 603, 672, 773, 882, 
  1000, 1127, 1262, 1334, 1407, 1560, 1722, 1896, 
  2080, 2166, 2264, 2460, 2670 
};
const int table_len = 21;

// 函式宣告 (Forward Declarations) - C++ 標準要求
float getTemperature(float resistance);
void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status);

float getTemperature(float resistance) {
    if (resistance <= res_table[0]) return temp_table[0];
    if (resistance >= res_table[table_len - 1]) return temp_table[table_len - 1];

    for (int i = 0; i < table_len - 1; i++) {
        if (resistance >= res_table[i] && resistance <= res_table[i+1]) {
            // 線性插值
            float slope = (temp_table[i+1] - temp_table[i]) / (res_table[i+1] - res_table[i]);
            return temp_table[i] + slope * (resistance - res_table[i]);
        }
    }
    return 0.0;
}

void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
  // 可在此處理發送成功/失敗的邏輯
}

void setup() {
  Serial.begin(115200);

  // 1. 初始化 OLED
  Wire.begin(OLED_SDA, OLED_SCL);
  if(!display.begin(SSD1306_SWITCHCAPVCC, 0x3C)) { 
    Serial.println(F("SSD1306 allocation failed"));
    for(;;);
  }
  display.clearDisplay();
  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0,0);
  display.println("Sensor Init...");
  display.display();

  // 2. 初始化 ADC
  analogReadResolution(12); // 12-bit (0-4095)

  // 3. 初始化 WiFi (ESP-NOW 需要 Station 模式)
  WiFi.mode(WIFI_STA);

  // 4. 初始化 ESP-NOW
  if (esp_now_init() != ESP_OK) {
    Serial.println("Error initializing ESP-NOW");
    return;
  }
  esp_now_register_send_cb(OnDataSent);

  // 5. 註冊 Peer
  memcpy(peerInfo.peer_addr, broadcastAddress, 6);
  peerInfo.channel = 0;  
  peerInfo.encrypt = false;
  if (esp_now_add_peer(&peerInfo) != ESP_OK){
    Serial.println("Failed to add peer");
    return;
  }
}

void loop() {
  // --- 讀取與計算 (濾波: 多次採樣 + 去除極值 + 平均) ---
  static unsigned long lastSendTime = 0;
  static unsigned long lastSwitchTime = 0;
  static int displayIndex = 0;

  // --- 1. 讀取所有 Sensor ---
  int activeCount = 0;
  int activeSensors[SENSOR_COUNT]; // 儲存有接上的 Sensor 索引
  float r_sensor = 0; // 將變數宣告移至迴圈外，以便後續顯示使用 (注意：這只會保留最後一個 Sensor 的值)
  float temp = 0;
  float resistances[SENSOR_COUNT]; // 新增陣列儲存電阻值以便顯示

  for (int k = 0; k < SENSOR_COUNT; k++) {
    // 濾波: 多次採樣 + 去除極值 + 平均
  const int numSamples = 20;    // 採樣次數
  const int numDiscard = 2;     // 去除頭尾極值數量 (共去除 2*2=4 個)
  int samples[numSamples];

  // 1. 連續採樣
  for (int i = 0; i < numSamples; i++) {
    samples[i] = analogRead(sensorPins[k]);
    delay(3); // 短暫延遲，確保採樣獨立性
  }

  // 2. 排序 (泡沫排序法，將數值由小排到大)
  for (int i = 0; i < numSamples - 1; i++) {
    for (int j = i + 1; j < numSamples; j++) {
      if (samples[i] > samples[j]) {
        int temp = samples[i];
        samples[i] = samples[j];
        samples[j] = temp;
      }
    }
  }

  // 3. 計算中間值的平均 (去除極大與極小值)
  long sum = 0;
  for (int i = numDiscard; i < numSamples - numDiscard; i++) {
    sum += samples[i];
  }
  float adcVal = (float)sum / (numSamples - 2 * numDiscard);

    // 判斷是否接上 Sensor (若 ADC 接近最大值 4095，代表開路/拔除)
    if (adcVal > 4000) {
      myData.temps[k] = -999.0; // 標記為無效
      continue;
    }

  // 轉換電壓 (ESP32-C3 ADC 預設參考電壓約 2.5V~3.3V，視衰減設定而定，這裡假設標準 3.3V 線性)
  // 建議實際使用時進行校正
  float voltage = (adcVal / 4095.0) * 3.3;
  
  // 計算 KTY84 電阻值: V_out = Vcc * R_sensor / (R_fixed + R_sensor)
  // => R_sensor = (V_out * R_fixed) / (Vcc - V_out)
  r_sensor = 0;
  if (3.3 - voltage > 0.1) { // 避免除以零
      r_sensor = (voltage * SERIES_RESISTOR) / (3.3 - voltage);
  }

  temp = getTemperature(r_sensor);
    myData.temps[k] = temp;
    resistances[k] = r_sensor; // 儲存電阻值
    activeSensors[activeCount++] = k;
  }
  
  // --- 顯示於 OLED ---
  if (millis() - lastSwitchTime > 2000) { // 每 2 秒切換顯示
    displayIndex++;
    lastSwitchTime = millis();
  }
  
  display.clearDisplay();
  display.setCursor(0, 0);
  display.println("Sender Mode");
  
  if (activeCount == 0) {
    display.setCursor(0, 10);
    display.setTextSize(1);
    display.println("No Sensors");
    display.println("Connected");
  } else {
    // 確保索引在範圍內
    int currentIdx = activeSensors[displayIndex % activeCount];
    float currentTemp = myData.temps[currentIdx];
    float currentRes = resistances[currentIdx];

    // 依據數量調整顯示
    if (activeCount == 1) {
      // 單一 Sensor: 顯示大字體
      display.setCursor(0, 0);
      display.setTextSize(1);
      display.print("Sensor "); display.println(currentIdx + 1);
      
      display.setCursor(0, 15);
      display.print("R: "); display.print((int)currentRes); display.println(" ohm");

      display.setCursor(0, 16);
      display.setTextSize(3); // 特大字體
      display.print(currentTemp, 1);
    } else {
      // 多個 Sensor: 輪播，顯示中字體
      display.setCursor(0, 0);
      display.setTextSize(1);
      display.print("Sensor "); display.print(currentIdx + 1);
      display.print(" ("); display.print((displayIndex % activeCount) + 1);
      display.print("/"); display.print(activeCount); display.println(")");

      display.setCursor(0, 15);
      display.print("R: "); display.print((int)currentRes); display.println(" ohm");

      display.setCursor(0, 16);
      display.setTextSize(2); // 中字體
      display.print(currentTemp, 1);
      display.setTextSize(1);
      display.print(" C");
    }
  }
  display.display();

  // --- 發送 ESP-NOW ---
  myData.temperature = temp;
  myData.deviceId = 1;
  
  esp_now_send(broadcastAddress, (uint8_t *) &myData, sizeof(myData));

  delay(1000); // 每秒更新一次
  if (millis() - lastSendTime > 1000) {
    esp_now_send(broadcastAddress, (uint8_t *) &myData, sizeof(myData));
    lastSendTime = millis();
  }
}