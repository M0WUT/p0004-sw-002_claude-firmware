// An Application page (issue #50): one of the Application's own LCD screens,
// showing whatever the Instrument needs (a voltage reading, say). It is not the
// Application Service's page, which lists its config like any other Service.
//
// Pages come first in the carousel. Soft Key 1 is always Next; Soft Keys 2-4
// belong to the page. The Soft Key Legend hides 5 s after the last press, and
// the first press after that only shows it again.
//
// The Icon Window (issue #71): Core's status icons are drawn over the page's
// top right corner, on an opaque background, on every page. A page keeps its
// full 320 x 170, but by convention keeps clear of that rectangle (kIconWindow*
// below): anything drawn there is hidden.
//
// Everything here runs in the Display task, the only task that may call
// lv_*(). OnKey() should hand work to the Application's own task (for example
// through a flag its Tick() reads) rather than do it there.
#pragma once
#include <cstddef>

// LVGL's object type, declared here so that this header (included everywhere
// through gte.h) doesn't need LVGL's headers. Pages include <lvgl.h>
// themselves.
typedef struct _lv_obj_t lv_obj_t;

namespace gte {

// The Icon Window's rectangle, in screen pixels.
constexpr int kIconWindowX = 150;
constexpr int kIconWindowY = 0;
constexpr int kIconWindowW = 170;
constexpr int kIconWindowH = 20;

class ApplicationPage {
 public:
  virtual ~ApplicationPage() = default;

  virtual const char *Title() const = 0;
  // Build the page's widgets on `screen` (320 x 170, background already set).
  // Called once, the first time the page is shown.
  virtual void Create(lv_obj_t *screen) = 0;
  // Called about every 100 ms while the page is shown, to update its widgets.
  virtual void Refresh() {}
  // Soft Keys 2-4: the legend label, or nullptr / "" for an unused key.
  virtual const char *KeyLabel(int key) const {
    (void)key;
    return nullptr;
  }
  virtual void OnKey(int key) { (void)key; }
};

class PageList {
 public:
  static constexpr size_t kMax = 8;
  void Add(ApplicationPage *page) {
    if (count_ < kMax) pages_[count_++] = page;
  }
  size_t count() const { return count_; }
  ApplicationPage *operator[](size_t i) const { return pages_[i]; }

 private:
  ApplicationPage *pages_[kMax] = {};
  size_t count_ = 0;
};

}  // namespace gte
