"""Operations and lifecycle shared by the five GardenPilot game engines."""
from threading import RLock
import time

import cv2

from garden_pilot.runtime.engine.ocr import EngineTextRecognition
from gpcore.core.events import communicate
from gpcore.core.icons import Icon
from gpcore.device.interaction_methods.keys import is_mouse_button, vk_key_dict
from gpcore.feature.Box import Box, find_box_by_name, find_boxes_by_name, find_boxes_within_boundary, relative_box
from gpcore.feature.FeatureSet import adjust_coordinates
from gpcore.task.exceptions import CannotFindException, HotkeyConfigException
from gpcore.util.color import calculate_color_percentage
from gpcore.util.config import Config
from gpcore.util.explorer import reveal_in_explorer
from gpcore.util.handler import Handler
from gpcore.util.logger import Logger
from gpcore.util.process import create_shortcut


class ExecutorOperation:
    def __init__(self, executor, app):
        self._executor, self._app = executor, app
        self.scene = executor.scene
        self.logger = Logger.get_logger(type(self).__name__)
        self.last_click_time = float("-inf")

    def validate_key(self, key):
        if isinstance(key, int):
            key = str(key)
        if isinstance(key, str) and ((len(key) == 1 and key.isascii() and key.isprintable())
                                     or key.upper() in vk_key_dict or is_mouse_button(key)):
            return key
        raise HotkeyConfigException(str(key))

    @property
    def executor(self):
        return self._executor

    @property
    def debug(self):
        return self.executor.debug

    @property
    def hwnd(self):
        return self.executor.device_manager.hwnd_window

    @property
    def width(self):
        return self.executor.method.width

    @property
    def height(self):
        return self.executor.method.height

    screen_width = width
    screen_height = height

    @property
    def frame(self):
        return self.executor.frame

    def exit_is_set(self):
        return self.executor.exit_event.is_set()

    def get_task_by_class(self, cls):
        return self.executor.get_task_by_class(cls)

    def start_device(self):
        return self._app.start_controller.start_device()

    def get_overlay_view(self):
        view = getattr(self._app, "get_overlay_view", None)
        return view() if view else None

    def clipboard(self):
        from garden_pilot.runtime.engine.diagnostics import read_clipboard_text

        return read_clipboard_text()

    def is_scene(self, the_scene):
        return isinstance(self.executor.scene, the_scene)

    def reset_scene(self):
        self.executor.reset_scene()

    def ensure_in_front(self):
        if self.hwnd is None or not self.hwnd.bring_to_front():
            self.logger.warning("无法将游戏窗口切换到前台")

    def is_browser(self):
        return (self.executor.device_manager.get_preferred_device() or {}).get("device") == "browser"

    def next_frame(self):
        return self.executor.next_frame()

    def sleep(self, timeout, reset_scene=True):
        if reset_scene:
            self.executor.sleep(timeout)
        else:
            self.executor.sleep(timeout, reset_scene=False)
        return True

    def check_interval(self, interval):
        if interval <= 0:
            return True
        now = time.time()
        if now - self.last_click_time < interval:
            return False
        self.last_click_time = now
        return True

    @staticmethod
    def draw_boxes(feature_name=None, boxes=None, color="red", debug=True):
        communicate.emit_draw_box(feature_name, boxes, color, debug=debug)

    def clear_box(self):
        communicate.clear_box.emit()

    def screenshot(self, name=None, frame=None, show_box=False, frame_box=None):
        if name is None:
            raise ValueError("截图需要名称")
        communicate.screenshot.emit(frame if frame is not None else self.frame, name, show_box, frame_box)

    def box_in_horizontal_center(self, box, off_percent=.02):
        return bool(box is not None and self.width > 0 and
                    abs((box.x + box.width * .5) / self.width - .5) < off_percent)

    def width_of_screen(self, percent):
        return int(self.width * percent)

    def height_of_screen(self, percent):
        return int(self.height * percent)

    def out_of_ratio(self):
        expected = self.executor.device_manager.supported_ratio
        return bool(expected and self.height and abs(self.width / self.height - expected) > .01)

    def box_of_screen_scaled(self, original_screen_width, original_screen_height, x_original, y_original,
                             to_x=0, to_y=0, width_original=0, height_original=0,
                             name=None, hcenter=False, vcenter=False, confidence=1.):
        result = adjust_coordinates(
            x_original, y_original, width_original or to_x - x_original, height_original or to_y - y_original,
            self.screen_width, self.screen_height, original_screen_width, original_screen_height,
            hcenter=hcenter, vcenter=vcenter)
        return Box(*result[:4], name=name, confidence=confidence)

    def box_of_screen(self, x, y, to_x=1., to_y=1., width=0., height=0., name=None,
                      hcenter=False, vcenter=False, confidence=1.):
        label = name if name is not None else f"{x} {y} {width} {height}"
        if self.out_of_ratio():
            h = self.height
            w = h * self.executor.device_manager.supported_ratio
            return self.box_of_screen_scaled(w, h, x*w, y*h, to_x*w, to_y*h, width*w, height*h,
                                             name=label, hcenter=hcenter, vcenter=vcenter, confidence=confidence)
        return relative_box(self.width, self.height, x, y, to_x=to_x, to_y=to_y, width=width,
                            height=height, name=label, confidence=confidence)

    def _click_mark(self, label, x, y):
        self.draw_boxes(label, [Box(max(0, x - 10), max(0, y - 10), 20, 20, name="click", confidence=-1)], "green")

    def click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True, down_time=.02,
              after_sleep=0, key="left", hcenter=False, vcenter=False):
        if isinstance(x, (Box, list)):
            if key == "left" and interval == -1:
                return self.click_box(x, move_back=move_back, move=move, down_time=down_time, after_sleep=after_sleep)
            return self.click_box(x, move_back=move_back, move=move, down_time=down_time,
                                  after_sleep=after_sleep, key=key, interval=interval)
        if 0 < x < 1 or 0 < y < 1:
            return self.click_relative(x, y, move_back=move_back, hcenter=hcenter, vcenter=vcenter, move=move,
                                       after_sleep=after_sleep, name=name, interval=interval, down_time=down_time, key=key)
        if not self.check_interval(interval):
            self.reset_scene()
            return False
        self._click_mark(f"{key}_click", x, y)
        result = self.executor.interaction.click(x, y, move_back=move_back, name=name, move=move,
                                                 down_time=down_time, key=key)
        if name and result is not False:
            self.logger.info(f"{key}_click {name} {x}, {y}")
        if after_sleep > 0 and result is not False:
            self.sleep(after_sleep)
        self.reset_scene()
        return result is not False

    def click_relative(self, x, y, move_back=False, hcenter=False, vcenter=False, move=True, after_sleep=0,
                       name=None, interval=-1, down_time=.02, key="left"):
        if self.out_of_ratio():
            h = self.height
            w = self.executor.device_manager.supported_ratio * h
            x, y = adjust_coordinates(x*w, y*h, 0, 0, self.screen_width, self.screen_height,
                                      w, h, hcenter=hcenter, vcenter=vcenter)[:2]
        else:
            x, y = self.width_of_screen(x), self.height_of_screen(y)
        return self.click(x, y, move_back, name=name, move=move, down_time=down_time, after_sleep=after_sleep,
                          interval=interval, key=key)

    def click_box(self, box=None, relative_x=.5, relative_y=.5, raise_if_not_found=False, move_back=False,
                  move=True, down_time=.01, after_sleep=1, *, key="left", interval=-1):
        if isinstance(box, list):
            box = box[0] if box else None
        if isinstance(box, str):
            box = self.get_box_by_name(box)
        if box is None:
            if raise_if_not_found:
                raise CannotFindException("没有找到可点击的区域")
            return None
        x, y = box.relative_with_variance(relative_x, relative_y)
        return self.click(x, y, name=box.name, move_back=move_back, move=move,
                          down_time=down_time, after_sleep=after_sleep, key=key, interval=interval)

    def click_box_if_name_match(self, boxes, names, relative_x=.5, relative_y=.5):
        candidate = find_box_by_name(boxes, names)
        if candidate is not None:
            self.click_box(candidate, relative_x, relative_y)
        return candidate

    def middle_click(self, *args, **kwargs):
        return self.click(*args, **kwargs, key="middle")

    def right_click(self, *args, **kwargs):
        return self.click(*args, **kwargs, key="right")

    def middle_click_relative(self, x, y, move_back=False, down_time=.01):
        return self.middle_click(self.width_of_screen(x), self.height_of_screen(y), move_back, down_time=down_time)

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        self._click_mark("mouse_down", x, y)
        self.reset_scene()
        return self.executor.interaction.mouse_down(x, y, name=name, key=key)

    def mouse_up(self, name=None, key="left"):
        result = self.executor.interaction.mouse_up(key=key)
        self.executor.reset_scene(check_enabled=False)
        return result

    def move(self, x, y):
        result = self.executor.interaction.move(x, y)
        self.reset_scene()
        return result

    def move_relative(self, x, y):
        return self.move(self.width_of_screen(x), self.height_of_screen(y))

    def scroll(self, x, y, count):
        self.draw_boxes("scroll", [Box(x, y, 10, 10, name="scroll")], "green")
        result = self.executor.interaction.scroll(x, y, count)
        self.reset_scene()
        return result

    def scroll_relative(self, x, y, count):
        return self.scroll(self.width_of_screen(x), self.height_of_screen(y), count)

    def swipe(self, from_x, from_y, to_x, to_y, duration=.5, after_sleep=.1, settle_time=0):
        self.draw_boxes("swipe", [Box(min(from_x, to_x), min(from_y, to_y),
                                     max(10, abs(to_x-from_x)), max(10, abs(to_y-from_y)), name="swipe")], "green")
        self.reset_scene()
        result = self.executor.interaction.swipe(from_x, from_y, to_x, to_y, int(duration * 1000),
                                                settle_time=settle_time)
        self.sleep(after_sleep)
        return result

    def swipe_relative(self, from_x, from_y, to_x, to_y, duration=.5, settle_time=0):
        return self.swipe(self.width_of_screen(from_x), self.height_of_screen(from_y),
                          self.width_of_screen(to_x), self.height_of_screen(to_y), duration, settle_time=settle_time)

    def back(self, *args, after_sleep=0, **kwargs):
        result = self.executor.interaction.back(*args, **kwargs)
        if after_sleep > 0:
            self.sleep(after_sleep)
        return result

    def input_text(self, text):
        return self.executor.interaction.input_text(text)

    def send_key(self, key, down_time=.02, interval=-1, after_sleep=0):
        valid = self.validate_key(key)
        self.reset_scene()
        if not self.check_interval(interval):
            return False
        self.draw_boxes("send_key", [Box(0, 0, 20, 20, name=f"send_key_{valid}", confidence=-1)], "green")
        result = self.executor.interaction.send_key(valid, down_time)
        if after_sleep > 0 and result is not False:
            self.sleep(after_sleep)
        return result is not False

    def send_key_down(self, key, after_sleep=0):
        valid = self.validate_key(key)
        self.reset_scene()
        sent = self.executor.interaction.send_key_down(valid)
        if after_sleep > 0 and sent is not False:
            self.sleep(after_sleep)
        return sent

    def send_key_up(self, key, after_sleep=0):
        sent = self.executor.interaction.send_key_up(self.validate_key(key))
        self.executor.reset_scene(check_enabled=False)
        if after_sleep > 0:
            self.sleep(after_sleep)
        return sent

    def get_global_config(self, option):
        return self.executor.global_config.get_config(option)

    def get_global_config_desc(self, option):
        return self.executor.global_config.get_config_desc(option)

    def wait_until(self, condition, time_out=0, pre_action=None, post_action=None, settle_time=-1,
                   raise_if_not_found=False):
        return self.executor.wait_condition(condition, time_out, pre_action, post_action,
                                            settle_time=settle_time, raise_if_not_found=raise_if_not_found)

    def wait_scene(self, scene_type=None, time_out=0, pre_action=None, post_action=None):
        return self.wait_until(lambda: self.executor.scene if scene_type is None or self.is_scene(scene_type) else None,
                               time_out, pre_action, post_action)

    def wait_click_box(self, condition, time_out=0, pre_action=None, post_action=None, raise_if_not_found=False):
        target = self.wait_until(condition, time_out, pre_action, post_action)
        self.click_box(target, raise_if_not_found=raise_if_not_found)
        return target

    def calculate_color_percentage(self, color, box):
        region = self.get_box_by_name(box)
        region.confidence = ratio = calculate_color_percentage(self.frame, color, region)
        self.draw_boxes(region.name, region)
        return ratio


_SCREEN_REGIONS = {
    "full_screen": (0, 0, 1, 1), "left": (0, 0, .5, 1), "right": (.5, 0, 1, 1),
    "top": (0, 0, 1, .5), "bottom": (0, .5, 1, 1),
    "top_left": (0, 0, .5, .5), "top_right": (.5, 0, 1, .5),
    "bottom_left": (0, .5, .5, 1), "bottom_right": (.5, .5, 1, 1),
}


class FindFeature(ExecutorOperation):
    def find_feature(self, feature_name=None, horizontal_variance=0, vertical_variance=0, threshold=0,
                     use_gray_scale=False, x=-1, y=-1, to_x=-1, to_y=-1, width=-1, height=-1, box=None,
                     canny_lower=0, canny_higher=0, frame_processor=None, template=None,
                     match_method=cv2.TM_CCOEFF_NORMED, screenshot=False, mask_function=None, frame=None,
                     limit=0, target_height=0):
        collection = self.executor.feature_set
        if collection is None:
            return []
        image = self.frame if frame is None else frame
        if image is None:
            return []
        region = self.get_box_by_name(box) if isinstance(box, str) else box
        return collection.find_feature(
            image, feature_name, horizontal_variance=horizontal_variance, vertical_variance=vertical_variance,
            threshold=threshold, use_gray_scale=use_gray_scale, x=x, y=y, to_x=to_x, to_y=to_y, width=width,
            height=height, box=region, canny_lower=canny_lower, canny_higher=canny_higher,
            frame_processor=frame_processor, template=template, match_method=match_method,
            screenshot=screenshot, mask_function=mask_function, limit=limit, target_height=target_height)

    def get_feature_by_name(self, name):
        collection = self.executor.feature_set
        if collection is None:
            raise ValueError(f"未加载模板 {name}")
        return collection.get_feature_by_name(self.frame, name)

    def get_box_by_name(self, name):
        if isinstance(name, Box):
            return name
        if name in _SCREEN_REGIONS:
            return self.box_of_screen(*_SCREEN_REGIONS[name], name=name)
        collection = self.executor.feature_set
        region = collection.get_box_by_name(self.frame, name) if collection is not None else None
        if region is None:
            raise ValueError(f"未找到区域 {name}")
        return region

    def find_one(self, feature_name=None, horizontal_variance=0, vertical_variance=0, threshold=0,
                 use_gray_scale=False, box=None, canny_lower=0, canny_higher=0, frame_processor=None,
                 template=None, mask_function=None, frame=None, match_method=cv2.TM_CCOEFF_NORMED,
                 screenshot=False, limit=1, target_height=0):
        hits = self.find_feature(feature_name=feature_name, horizontal_variance=horizontal_variance,
                                 vertical_variance=vertical_variance, threshold=threshold,
                                 use_gray_scale=use_gray_scale, box=box, canny_lower=canny_lower,
                                 canny_higher=canny_higher, frame_processor=frame_processor, template=template,
                                 mask_function=mask_function, frame=frame, match_method=match_method,
                                 screenshot=screenshot, limit=limit, target_height=target_height)
        return max(hits, key=lambda hit: hit.confidence, default=None)

    def find_feature_and_set(self, features, horizontal_variance=0, vertical_variance=0, threshold=0):
        if features is None:
            raise ValueError("需要模板名称")
        found = True
        for name in (features,) if isinstance(features, str) else features:
            match = self.find_one(name, horizontal_variance, vertical_variance, threshold)
            setattr(self, name, match)
            found &= match is not None
        return found

    def wait_feature(self, feature, horizontal_variance=0, vertical_variance=0, threshold=0, time_out=0,
                     pre_action=None, post_action=None, use_gray_scale=False, box=None, raise_if_not_found=False,
                     canny_lower=0, canny_higher=0, settle_time=-1, frame_processor=None, target_height=0):
        def probe():
            return self.find_one(feature, horizontal_variance, vertical_variance, threshold,
                                 use_gray_scale=use_gray_scale, box=box, canny_lower=canny_lower,
                                 canny_higher=canny_higher, frame_processor=frame_processor, target_height=target_height)

        return self.wait_until(probe, time_out=time_out, pre_action=pre_action, post_action=post_action,
                               settle_time=settle_time, raise_if_not_found=raise_if_not_found)

    def wait_click_feature(self, feature, horizontal_variance=0, vertical_variance=0, threshold=0, relative_x=.5,
                           relative_y=.5, time_out=0, pre_action=None, post_action=None, box=None,
                           raise_if_not_found=True, use_gray_scale=False, canny_lower=0, canny_higher=0,
                           click_after_delay=0, settle_time=-1, after_sleep=0, target_height=0):
        target = self.wait_feature(feature, horizontal_variance, vertical_variance, threshold,
                                   time_out=time_out, pre_action=pre_action, post_action=post_action, box=box,
                                   raise_if_not_found=raise_if_not_found, use_gray_scale=use_gray_scale,
                                   canny_lower=canny_lower, canny_higher=canny_higher, settle_time=settle_time,
                                   target_height=target_height)
        if target is None:
            return False
        if click_after_delay > 0:
            self.sleep(click_after_delay)
        return self.click_box(target, relative_x, relative_y, after_sleep=after_sleep) is not False

    def _match_box_features(self, box, names, threshold, use_gray_scale, canny_lower, canny_higher,
                            frame_processor, mask_function, first):
        best = None
        for name in names:
            hit = self.find_one(name, box=box, threshold=threshold, use_gray_scale=use_gray_scale,
                                canny_lower=canny_lower, canny_higher=canny_higher,
                                frame_processor=frame_processor, mask_function=mask_function)
            if hit is not None:
                if first:
                    return hit
                if best is None or hit.confidence > best.confidence:
                    best = hit
        return best

    def find_best_match_in_box(self, box, to_find, threshold, use_gray_scale=False, canny_lower=0, canny_higher=0,
                               frame_processor=None, mask_function=None):
        return self._match_box_features(box, to_find, threshold, use_gray_scale, canny_lower, canny_higher,
                                        frame_processor, mask_function, False)

    def find_first_match_in_box(self, box, to_find, threshold, use_gray_scale=False, canny_lower=0, canny_higher=0,
                                frame_processor=None, mask_function=None):
        return self._match_box_features(box, to_find, threshold, use_gray_scale, canny_lower, canny_higher,
                                        frame_processor, mask_function, True)

    def feature_exists(self, feature_name):
        collection = self.executor.feature_set
        return collection is not None and collection.feature_exists(feature_name)

    def on_feature(self, boxes):
        pass


class OCR(EngineTextRecognition, FindFeature):
    def _emit_ocr(self, name, region, hits):
        self.draw_boxes("ocr" + name, hits)
        self.draw_boxes("ocr_zone" + name, [region], "blue")


class BaseTask(OCR):
    """Own task configuration, status, and hooks for the dispatcher."""

    def __init__(self, executor, app):
        super().__init__(executor, app)
        self.name = type(self).__name__
        self.description = ""
        self.instructions = self.capture_config = self.config = None
        self.info, self.default_config = {}, {}
        self.config_description, self.config_type = {}, {}
        self.global_config_names, self.supported_languages = [], []
        self._enabled = self._paused = self.running = self.exit_after_task = False
        self.enable_after_start = self.support_schedule_task = self.show_create_shortcut = False
        self.group_name = self.icon = self.first_run_alert = None
        self.group_icon = Icon.SYNC
        self.visible = True
        self.trigger_interval = self.last_trigger_time = self.start_time = 0
        self.sleep_check_interval, self.last_sleep_check_time, self.in_sleep_check = -1, 0, False
        self.lock = RLock()
        self._handler = None

    @property
    def handler(self):
        with self.lock:
            if self._handler is None:
                self._handler = Handler(self.executor.exit_event, self.name)
            return self._handler

    @property
    def hwnd_title(self):
        return self.hwnd.hwnd_title if self.hwnd else ""

    @property
    def enabled(self):
        return self._enabled

    @property
    def paused(self):
        return self._paused

    def after_init(self, executor=None, scene=None):
        if executor is not None:
            self._executor = executor
        self.scene = self.executor.scene if scene is None else scene
        self.load_config()
        self.on_create()

    def load_config(self):
        self.config = Config(type(self).__name__, self.default_config, validator=self.validate)

    def validate(self, key, value):
        error = self.validate_config(key, value)
        return not bool(error), error or None

    def validate_config(self, key, value):
        pass

    def should_trigger(self):
        if self.trigger_interval <= 0:
            return True
        now = time.time()
        if now - self.last_trigger_time > self.trigger_interval:
            self.last_trigger_time = now
            return True
        return False

    def get_status(self):
        if self.running:
            return "Running"
        if not self.enabled:
            return "Not Started"
        return "Paused" if self.paused else "In Queue"

    def ensure_capture(self, config=None):
        options = self.capture_config if config is None else config
        if options:
            return self.executor.device_manager.ensure_capture(options)

    def update_capture(self, config):
        return self.executor.device_manager.update_capture(config)

    def enable(self):
        if not self.enabled:
            self.info_clear()
            self.ensure_capture()
            interaction = self.executor.interaction
            if interaction is not None:
                interaction.on_run()
            self._enabled = True
            self.executor.enqueue_onetime_task(self)
        communicate.task.emit(self)

    def disable(self):
        self._enabled = False
        self.executor.remove_onetime_task(self)
        self.executor._wake_executor()
        communicate.task.emit(self)

    def start(self):
        self.enable()
        self.executor.start()

    def pause(self):
        if isinstance(self, TriggerTask):
            self.executor.pause()
        else:
            self.executor.pause(self)
            self._paused = True
            communicate.task.emit(self)
        if self.executor.is_executor_thread():
            self.sleep(1)

    def unpause(self):
        self._paused = False
        self.executor.start()
        communicate.task.emit(self)

    def run_task_by_class(self, cls):
        task = self.get_task_by_class(cls)
        if task is None:
            raise ValueError(f"任务未注册 {cls.__name__}")
        previous = task.info
        task.info = self.info
        try:
            return task.run()
        except Exception as error:
            self.log_error(f"{cls.__name__} 执行失败 ", error)
            raise
        finally:
            task.info = previous

    def add_first_run_alert(self, first_run_alert):
        self.first_run_alert = first_run_alert
        self.default_config["_first_run_alert"] = ""

    def add_exit_after_config(self):
        self.default_config["Exit After Task"] = False
        self.config_description["Exit After Task"] = "Exit the Game and the App after Successfully Executing the Task"

    def create_shortcut(self):
        index = self.executor.onetime_tasks.index(self) + 1
        first = create_shortcut(shortcut_name_post=f" {self.name}", arguments=f"-t {index}")
        if first:
            create_shortcut(shortcut_name_post=f" {self.name} exit_after", arguments=f"-t {index} -e")
            reveal_in_explorer(first)

    def tr(self, message):
        return self._app.tr(message)

    def info_clear(self):
        self.info.clear()

    def info_add(self, key, count=1):
        self.info[key] = self.info.get(key, 0) + count

    def info_incr(self, key, inc=1):
        self.info_add(key, inc)

    def info_add_to_list(self, key, item):
        self.info.setdefault(key, []).extend(item if isinstance(item, list) else [item])

    def info_set(self, key, value):
        self.info[key] = value
        if key not in {"Log", "Error"}:
            self.logger.info(f"{key} {value}")

    def info_get(self, *args, **kwargs):
        return self.info.get(*args, **kwargs)

    def _notification_images(self, images=None, screenshot=False):
        frames = list(images) if isinstance(images, (tuple, list)) else [images]
        if screenshot:
            frames.append(self.executor.nullable_frame())
        return [img.copy() if hasattr(img, "copy") else img for img in frames if img is not None]

    def _write_log_images(self, message, images=None, screenshot=False):
        frames = self._notification_images(images, screenshot)
        for index, frame in enumerate(frames, 1):
            communicate.screenshot.emit(frame, f"log/log_{index}", False, None)
        return frames

    def notification(self, message, title=None, error=False, tray=False, show_tab=None, params=None,
                     images=None, screenshot=False):
        frames = self._notification_images(images, screenshot)
        for index, frame in enumerate(frames, 1):
            communicate.screenshot.emit(frame, f"notification/notification_{index}", False, None)
        communicate.notification.emit(message, title, error, tray, show_tab, params, frames)

    def _log_media(self, message, notify, images, screenshot, error=False):
        if notify:
            self.notification(message, error=error, tray=True, images=images, screenshot=screenshot)
        else:
            self._write_log_images(message, images, screenshot)

    def log_info(self, message, notify=False, images=None, screenshot=False):
        self.logger.info(message)
        self.info_set("Log", message)
        self._log_media(message, notify, images, screenshot)

    def log_debug(self, message, notify=False, images=None, screenshot=False):
        self.logger.debug(message)
        self._log_media(message, notify, images, screenshot)

    def log_warning(self, message, notify=False, images=None, screenshot=False):
        self.logger.warning(message)
        self.info_set("Warning", message)
        self._log_media(message, notify, images, screenshot)

    def log_error(self, message, exception=None, notify=False, images=None, screenshot=False):
        self.logger.error(message, exception)
        if exception is not None:
            message = f"{message}{exception}"
        self.info_set("Error", message)
        self._log_media(message, notify, images, True, error=True)

    def go_to_tab(self, tab):
        communicate.tab.emit(tab)

    def find_boxes(self, boxes, match=None, boundary=None):
        selected = find_boxes_by_name(boxes, match) if match else boxes
        if boundary:
            region = self.get_box_by_name(boundary) if isinstance(boundary, str) else boundary
            return find_boxes_within_boundary(selected, region)
        return selected

    def on_create(self):
        pass

    def post_init(self):
        pass

    def on_destroy(self):
        if self._handler is not None:
            self._handler.stop()

    def sleep_check(self):
        pass

    def run(self):
        pass

    def trigger(self):
        return True


class TriggerTask(BaseTask):
    def __init__(self, executor, app):
        super().__init__(executor, app)
        self.default_config["_enabled"] = False

    def on_create(self):
        self._enabled = bool(self.config.get("_enabled", False))

    def get_status(self):
        return "Enabled" if self.enabled else "Disabled"

    def enable(self):
        super().enable()
        self.config["_enabled"] = True

    def disable(self):
        super().disable()
        self.config["_enabled"] = False
