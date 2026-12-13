#include "gte/service_helper.h"

#include <STM32FreeRTOS.h>

#include <cstdio>

#include "gte/config.h"
#include "gte/core_errors.h"
#include "gte/fatal.h"
#include "gte/gte.h"
#include "gte/watchdog.h"

namespace gte {

void ServiceHelper::RegisterService(BaseService *s) {
  if (count_ < kMaxServices) {
    s->CaptureDefaults();
    services_[count_++] = s;
  }
}

// A parameter past kMaxConfigParams would be dropped from every interface.
static void CheckConfigCount(BaseService *s) {
  static ConfigList list;  // before the scheduler: off the main stack
  list.Clear();
  s->Config(&list);
  for (size_t i = 0; i < list.count(); i++) {
    const ConfigParam &p = list[i];
    if (p.link_id && !p.value) {
      char msg[80];
      snprintf(msg, sizeof(msg), "%s's %s: no %s %s", s->name(), p.id,
               ServiceName(p.link_service), p.link_id);
      Fatal("ServiceHelper", errors::kLinkedConfigParamMissing, msg);
    }
  }
  if (list.declared() <= kMaxConfigParams) return;
  char msg[64];
  snprintf(msg, sizeof(msg), "%s declares %u, the limit is %u", s->name(),
           static_cast<unsigned>(list.declared()),
           static_cast<unsigned>(kMaxConfigParams));
  Fatal("ServiceHelper", errors::kTooManyConfigParams, msg);
}

void ServiceHelper::InitialiseAll(void (*before)(BaseService *)) {
  for (size_t i = 0; i < count_; i++) {
    if (before) before(services_[i]);
    services_[i]->RunInitialise();
  }
  // After Initialise(): a Service may declare parameters for what it found. And
  // after every Service's: a Linked Config Parameter may be a later one's.
  for (size_t i = 0; i < count_; i++) CheckConfigCount(services_[i]);
}

BaseService *ServiceHelper::Get(ServiceId id) {
  for (size_t i = 0; i < count_; i++)
    if (services_[i]->id() == id) return services_[i];
  return nullptr;
}

BaseService *ServiceHelper::ForTask(void *task) {
  for (size_t i = 0; i < count_; i++)
    if (services_[i]->task_handle == task) return services_[i];
  return nullptr;
}

void ServiceHelper::TaskMain(void *arg) {
  BaseService *s = static_cast<BaseService *>(arg);
  const TickType_t period = pdMS_TO_TICKS(s->task_settings().tick_period_ms);
  TickType_t last = xTaskGetTickCount();
  for (;;) {
    s->RunTick();
    watchdog().Checkin(s->watchdog_id);
    vTaskDelayUntil(&last, period);
  }
}

void ServiceHelper::Start() {
  for (size_t i = 0; i < count_; i++) {
    BaseService *s = services_[i];
    const auto &t = s->task_settings();
    uint32_t deadline = t.tick_period_ms * 2 > Watchdog::kDefaultDeadlineMs
                            ? t.tick_period_ms * 2
                            : Watchdog::kDefaultDeadlineMs;
    TaskHandle_t h = nullptr;
    xTaskCreate(TaskMain, s->name(), t.stack_words, s, t.priority, &h);
    s->task_handle = h;
    s->watchdog_id = watchdog().RegisterTask(s->name(), deadline, h);
  }
  HelperLog("ServiceHelper", LogLevel::kInfo,
            "All Services initialised; starting the scheduler");
  watchdog().Start();
  vTaskStartScheduler();
  for (;;) {
  }
}

}  // namespace gte
