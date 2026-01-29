#include <unistd.h> // 用於 sleep
#include "usb_relay_device.h"
#pragma comment(lib, "usb_relay_device.lib")

#define CYCLE_DURATION 600 // 10 分鐘週期

int main() {
    int start_duration; // "Start" 的時間
    printf("請輸入 'Start' 的持續時間 (秒)：");
    scanf("%d", &start_duration);

    if (start_duration <= 0 || start_duration >= CYCLE_DURATION) {
        printf("無效的 'Start' 時間，請輸入 1 到 %d 之間的值。\n", CYCLE_DURATION - 1);
        return -1;
    }

    int stop_duration = CYCLE_DURATION - start_duration; // "Stop" 的時間

    // 初始化繼電器庫
    if (usb_relay_init() != 0) {
        printf("初始化失敗！\n");
        return -1;
    }

    // 查找並打開繼電器設備
    usb_relay_device_info *info = usb_relay_device_enumerate();
    if (info == NULL) {
        printf("未檢測到繼電器設備！\n");
        usb_relay_exit();
        return -1;
    }

    usb_relay_device_handle *handle = usb_relay_device_open(info);
    if (handle == NULL) {
        printf("無法打開繼電器設備！\n");
        usb_relay_device_free_enumerate(info);
        usb_relay_exit();
        return -1;
    }

    printf("繼電器設備已成功連接。\n");
    printf("'Start' 時間：%d 秒，'Stop' 時間：%d 秒。\n", start_duration, stop_duration);

    // 主循環
    while (1) {
        // 控制 "Start" 繼電器 (通道 1)
        printf("啟動 'Start' 繼電器...\n");
        if (usb_relay_device_open_one_relay_channel(handle, 1) != 0) {
            printf("'Start' 繼電器開啟失敗！\n");
        } else {
            sleep(1); // 繼電器導通 1 秒
            usb_relay_device_close_one_relay_channel(handle, 1); // 關閉繼電器
            printf("'Start' 繼電器關閉。\n");
        }

        // 等待 'Start' 時間
        sleep(start_duration);

        // 控制 "Stop" 繼電器 (通道 2)
        printf("啟動 'Stop' 繼電器...\n");
        if (usb_relay_device_open_one_relay_channel(handle, 2) != 0) {
            printf("'Stop' 繼電器開啟失敗！\n");
        } else {
            sleep(1); // 繼電器導通 1 秒
            usb_relay_device_close_one_relay_channel(handle, 2); // 關閉繼電器
            printf("'Stop' 繼電器關閉。\n");
        }

        // 等待 'Stop' 時間
        sleep(stop_duration);
    }

    // 清理資源
    usb_relay_device_free_enumerate(info);
    usb_relay_exit();

    return 0;
}
