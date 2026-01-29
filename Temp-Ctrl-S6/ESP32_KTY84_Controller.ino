/*
 * S6-DUTY ESP32 Firmware for KTY84-130 & Relay Control
 * Compatible with Main_Controller.py (V31)
 * 
 * Hardware Connection:
 * --------------------
 * 1. KTY84-130 Sensor (PTC Thermistor):
 *    - Circuit: Voltage Divider
 *    - 3.3V ---[R_FIXED]---+---[KTY84]--- GND
 *                        |
 *                        +--- GPIO 34 (ADC Pin)
 *    
 *    * Note: KTY84 resistance increases with temperature.
 *      @100°C = 1000 Ohm.
 * 
 * 2. Relays:
 *    - Relay 1 (Control 'A'/'a'): GPIO 26
 *    - Relay 2 (Control 'B'/'b'): GPIO 27
 *    - Active HIGH or LOW depends on your relay module (Configurable below).
 */

#include <Arduino.h>

// ==========================================
// 參數設定
// ==========================================

// 腳位定義
const int PIN_ADC_KTY   = 0; // 類比輸入 (建議使用 ADC1 通道)
const int PIN_RELAY_1   = 26; // 繼電器 1
const int PIN_RELAY_2   = 27; // 繼電器 2

// 電路參數
const float VCC_REF     = 3.3;  // ESP32 參考電壓 (V)
const float R_FIXED     = 1000.0; // 分壓電阻阻值 (Ohm), 建議 1k
const int   ADC_RES     = 4095; // ESP32 ADC 解析度 (12-bit)

// KTY84-130 特性參數 (Datasheet)
// R(T) = R_ref * (1 + A*(T-T_ref) + B*(T-T_ref)^2)
// T_ref = 100°C, R_ref = 1000 Ohm
const float KTY_A       = 7.618e-3;
const float KTY_B       = 1.887e-5;
const float R_REF       = 1000.0;

// 繼電器觸發電位 (依模組硬體調整)
const int RELAY_ON      = HIGH; 
const int RELAY_OFF     = LOW;

// 變數
unsigned long lastTempTime = 0;
const int TEMP_INTERVAL = 100; // 溫度回傳間隔 (ms)

// 平滑濾波
const int NUM_SAMPLES = 10;
int adcBuffer[NUM_SAMPLES];
int bufferIndex = 0;

void setup() {
  // 初始化序列埠 (需與 Python 端一致)
  Serial.begin(115200);
  
  // 初始化腳位
  pinMode(PIN_RELAY_1, OUTPUT);
  pinMode(PIN_RELAY_2, OUTPUT);
  pinMode(PIN_ADC_KTY, INPUT);
  
  // 預設關閉繼電器
  digitalWrite(PIN_RELAY_1, RELAY_OFF);
  digitalWrite(PIN_RELAY_2, RELAY_OFF);

  // ADC 設定 (視需求調整衰減)
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db); // 允許讀取到約 3.3V (視板子而定)
  
  Serial.println("ESP32 KTY84 Controller Ready");
}

void loop() {
  // 1. 處理 Python 發送的指令
  handleSerialCommand();

  // 2. 定時讀取溫度並回傳
  if (millis() - lastTempTime >= TEMP_INTERVAL) {
    lastTempTime = millis();
    
    float temperature = readKTY84Temperature();
    
    // 格式必須為 "T:數值"，Python 才能解析
    Serial.print("T:");
    Serial.println(temperature, 2);
  }
}

void handleSerialCommand() {
  if (Serial.available() > 0) {
    char cmd = Serial.read();
    
    // 對應 Main_Controller.py 的指令邏輯
    switch (cmd) {
      case 'A': // Relay 1 ON
        digitalWrite(PIN_RELAY_1, RELAY_ON);
        break;
      case 'a': // Relay 1 OFF
        digitalWrite(PIN_RELAY_1, RELAY_OFF);
        break;
      case 'B': // Relay 2 ON
        digitalWrite(PIN_RELAY_2, RELAY_ON);
        break;
      case 'b': // Relay 2 OFF
        digitalWrite(PIN_RELAY_2, RELAY_OFF);
        break;
    }
  }
}

float readKTY84Temperature() {
  // 讀取 ADC (簡單平均濾波)
  long sum = 0;
  for (int i = 0; i < NUM_SAMPLES; i++) {
    sum += analogRead(PIN_ADC_KTY);
    delay(1);
  }
  float adcVal = (float)sum / NUM_SAMPLES;
  
  // 防止除以零或開路
  if (adcVal >= ADC_RES - 1 || adcVal == 0) return -999.0;

  // 計算分壓電壓
  float vOut = (adcVal / ADC_RES) * VCC_REF;
  
  // 計算 KTY84 電阻值
  // 電路: 3.3V -- R_FIXED -- Vout -- KTY84 -- GND
  // Vout = 3.3 * (R_kty / (R_fixed + R_kty))
  // => R_kty = (Vout * R_fixed) / (3.3 - Vout)
  float rKty = (vOut * R_FIXED) / (VCC_REF - vOut);
  
  // 利用二次方程式反推溫度
  // R = 1000 * (1 + A*dT + B*dT^2), where dT = T - 100
  // Let x = dT.  1000*B*x^2 + 1000*A*x + (1000 - R) = 0
  // ax^2 + bx + c = 0
  
  float a = R_REF * KTY_B;
  float b = R_REF * KTY_A;
  float c = R_REF - rKty;
  
  float delta = b*b - 4*a*c;
  
  if (delta < 0) return -999.0; // 錯誤數值
  
  // 解一元二次方程式 (取正根或合理根)
  // KTY 為 PTC，電阻隨溫度上升
  float dT = (-b + sqrt(delta)) / (2 * a);
  
  float temp = 100.0 + dT;
  
  return temp;
}
