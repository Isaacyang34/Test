#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <esp_now.h>
#include <WiFi.h>
const int NUM_TEMP_POINTS = 27;

struct TempResist {
    int temperature;
    int resistance;
};

const TempResist temp_resist_table[NUM_TEMP_POINTS] = {
    {20, 581},
    {25, 603},
    {30, 626},
    {35, 649},
    {40, 672},
    {45, 697},
    {50, 722},
    {55, 748},
    {60, 773},
    {65, 800},
    {70, 826},
    {75, 854},
    {80, 882},
    {85, 911},
    {90, 940},
    {95, 970},
    {100, 1000},
    {105, 1031},
    {110, 1062},
    {115, 1095},
    {120, 1127},
    {125, 1161},
    {130, 1194},
    {135, 1228},
    {140, 1262},
    {145, 1298},
    {150, 1334}
};

float get_temperature_from_resistance(float resistance) {
    // Find the two points in the table that bracket the resistance
    int i;
    for (i = 0; i < NUM_TEMP_POINTS - 1; i++) {
        if (resistance >= temp_resist_table[i].resistance && resistance <= temp_resist_table[i+1].resistance) {
            // Linear interpolation
            float temp_range = temp_resist_table[i+1].temperature - temp_resist_table[i].temperature;
            float resist_range = temp_resist_table[i+1].resistance - temp_resist_table[i].resistance;
            float resist_diff = resistance - temp_resist_table[i].resistance;
            return temp_resist_table[i].temperature + (resist_diff / resist_range) * temp_range;
        }
    }

    // Handle out of range values
    if (resistance < temp_resist_table[0].resistance) {
        return temp_resist_table[0].temperature; // Return min temp
    }
    if (resistance > temp_resist_table[NUM_TEMP_POINTS - 1].resistance) {
        return temp_resist_table[NUM_TEMP_POINTS - 1].temperature; // Return max temp
    }
    
    return -999; // Should not happen
}

// --- 硬體定義 ---
#define SCREEN_WIDTH 72
#define SCREEN_HEIGHT 40
#define OLED_SDA 5
#define OLED_SCL 6
#define ADC_PIN 0        // GPIO 0 (A0)
#define SERIES_RESISTOR 2200.0 // 分壓電阻 2.2k

// --- OLED 設定 ---
Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, -1);

// --- ESP-NOW 資料結構 ---
typedef struct struct_message {
    float temperature;
    int deviceId;
} struct_message;

struct_message myData;
esp_now_peer_info_t peerInfo;

// 廣播地址 (發送給所有監聽的設備)
uint8_t broadcastAddress[] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

// 函式宣告
void OnDataSent(const uint8_t *mac_addr, esp_now_send_status_t status);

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
  const int numSamples = 20;
  const int numDiscard = 2;
  int samples[numSamples];

  for (int i = 0; i < numSamples; i++) {
    samples[i] = analogRead(ADC_PIN);
    delay(3);
  }

  for (int i = 0; i < numSamples - 1; i++) {
    for (int j = i + 1; j < numSamples; j++) {
      if (samples[i] > samples[j]) {
        int temp_swap = samples[i];
        samples[i] = samples[j];
        samples[j] = temp_swap;
      }
    }
  }

  long sum = 0;
  for (int i = numDiscard; i < numSamples - numDiscard; i++) {
    sum += samples[i];
  }
  float adcVal = (float)sum / (numSamples - 2 * numDiscard);

  float temp = -999.0;
  float r_sensor = 0;

  if (adcVal <= 4000) {
    float voltage = (adcVal / 4095.0) * 3.3;
    if (3.3 - voltage > 0.1) {
        r_sensor = (voltage * SERIES_RESISTOR) / (3.3 - voltage);
    }
    temp = get_temperature_from_resistance(r_sensor);
  }

  // --- 顯示於 OLED ---
  display.clearDisplay();
  display.setCursor(0, 0);
  display.setTextSize(1);
  display.println("KTY84-130 Temp");

  if (temp <= -999.0) {
    display.setCursor(0, 15);
    display.setTextSize(1);
    display.println("No Sensor");
  } else {
    display.setCursor(0, 12);
    display.print("R: "); display.print((int)r_sensor); display.println(" ohm");
    
    display.setCursor(0, 24);
    display.setTextSize(2);
    display.print(temp, 1);
    display.print(" C");
  }
  display.display();

  // --- 發送 ESP-NOW ---
  myData.temperature = temp;
  myData.deviceId = 1;
  esp_now_send(broadcastAddress, (uint8_t *) &myData, sizeof(myData));

  delay(1000); // 每秒更新一次
}
