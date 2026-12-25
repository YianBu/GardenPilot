from __future__ import annotations

_PATCH_INSTALLED = False


def install_startup_patches():
    global _PATCH_INSTALLED
    if _PATCH_INSTALLED:
        return

    from ap_engine.core.i18n import ensure_mo_compiled
    from ap_engine.patches.cascade_dropdown_patch import install_cascade_dropdown_patch
    from ap_engine.patches.child_session_patch import install_child_session_patch
    from ap_engine.patches.key_mapping_settings_patch import install_key_mapping_settings_patch
    from ap_engine.patches.manual_screenshot_patch import install_manual_screenshot_patch
    from ap_engine.patches.no_frame_task_patch import install_no_frame_task_patch
    from ap_engine.patches.ocr_text_fix_patch import install_ocr_text_fix_patch
    from ap_engine.patches.overlay_blur_persist_patch import install_overlay_blur_persist_patch
    from ap_engine.patches.screenshot_sidecar_patch import install_screenshot_sidecar_patch
    from ap_engine.patches.start_login_page_patch import install_start_login_page_patch
    from ap_engine.patches.task_config_lock_patch import install_task_config_lock_patch
    from ap_engine.patches.task_login_patch import install_task_login_patch

    ensure_mo_compiled()
    install_cascade_dropdown_patch()
    install_child_session_patch()
    install_key_mapping_settings_patch()
    install_manual_screenshot_patch()
    install_no_frame_task_patch()
    install_ocr_text_fix_patch()
    install_overlay_blur_persist_patch()
    install_screenshot_sidecar_patch()
    install_start_login_page_patch()
    install_task_config_lock_patch()
    install_task_login_patch()
    _PATCH_INSTALLED = True
