#pragma once

#include <esp_task_wdt.h>

inline bool initialize_watchdog() {
    return esp_task_wdt_init(5, true) == ESP_OK;
}

inline bool subscribe_watchdog() {
    const auto status = esp_task_wdt_status(nullptr);
    if (status == ESP_OK) {
        return true;
    }
    return esp_task_wdt_add(nullptr) == ESP_OK;
}
