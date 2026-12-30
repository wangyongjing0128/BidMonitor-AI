"""
GUI界面模块 V3 - 支持多邮箱配置
"""
import copy
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext, simpledialog, colorchooser, filedialog
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
try:
    from PIL import Image, ImageTk, ImageEnhance
    PIL_AVAILABLE = True
except ImportError:
    PIL_AVAILABLE = False

from . import paths
from .application import DesktopApplication
from .monitor_core import get_all_crawlers
from .updates import REPOSITORY
from .utils.system import SystemTray
from .redaction import SecretRedactionFilter, redact_text

# 邮箱服务商配置
EMAIL_PROVIDERS = {
    "QQ邮箱": {"smtp_server": "smtp.qq.com", "smtp_port": 465},
    "163邮箱": {"smtp_server": "smtp.163.com", "smtp_port": 465},
    "126邮箱": {"smtp_server": "smtp.126.com", "smtp_port": 465},
    "阿里邮箱": {"smtp_server": "smtp.aliyun.com", "smtp_port": 465},
    "Gmail": {"smtp_server": "smtp.gmail.com", "smtp_port": 587},
    "Outlook": {"smtp_server": "smtp.office365.com", "smtp_port": 587},
}


def _run_notification_test(application, channel, config, recipient=None, parent=None):
    """GUI 只在用户看过披露并同意后，才把 consent=True 交给桌面 Module。"""
    if recipient is None:
        pending = application.test_notification(channel, config)
    else:
        pending = application.test_notification(channel, config, recipient)
    if pending.get("status") != "consent_required":
        return pending
    if not messagebox.askyesno("确认真实渠道验证", pending["message"], parent=parent):
        return None
    if recipient is None:
        return application.test_notification(channel, config, consent=True)
    return application.test_notification(channel, config, recipient, consent=True)


class ToolTip:
    """悬停提示工具类"""
    
    def __init__(self, widget, text, delay=500):
        self.widget = widget
        self.text = text
        self.delay = delay
        self.tip_window = None
        self.id = None
        self.x = self.y = 0
        
        self.widget.bind("<Enter>", self.enter)
        self.widget.bind("<Leave>", self.leave)
        self.widget.bind("<ButtonPress>", self.leave)
        
    def enter(self, event=None):
        self.schedule()
        
    def leave(self, event=None):
        self.unschedule()
        self.hidetip()
        
    def schedule(self):
        self.unschedule()
        self.id = self.widget.after(self.delay, self.showtip)
        
    def unschedule(self):
        id = self.id
        self.id = None
        if id:
            self.widget.after_cancel(id)
            
    def showtip(self, event=None):
        x = y = 0
        x, y, cx, cy = self.widget.bbox("insert")
        x += self.widget.winfo_rootx() + 25
        y += self.widget.winfo_rooty() + 25
        
        # 创建浮窗
        self.tip_window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True) # 去掉标题栏
        tw.wm_geometry(f"+{x}+{y}")
        
        label = tk.Label(tw, text=self.text, justify=tk.LEFT,
                       background="#ffffe0", relief=tk.SOLID, borderwidth=1,
                       font=("Microsoft YaHei", 9))
        label.pack(ipadx=1)
        
    def hidetip(self):
        tw = self.tip_window
        self.tip_window = None
        if tw:
            tw.destroy()


class AITransparencyDialog(tk.Toplevel):
    """Scrollable, Chinese confirmation for the exact AI disclosure being saved."""

    def __init__(self, parent, disclosure, title="AI 数据外发与费用确认",
                 confirm_text="确认并启用 AI"):
        super().__init__(parent)
        self.confirmed = False
        self.title(title)
        self.transient(parent)
        width = min(760, max(560, parent.winfo_screenwidth() - 40))
        height = min(680, max(480, parent.winfo_screenheight() - 80))
        self.geometry(f"{width}x{height}")
        self.minsize(480, 400)

        main = ttk.Frame(self, padding=15)
        main.pack(fill=tk.BOTH, expand=True)
        buttons = ttk.Frame(main)
        buttons.pack(side=tk.BOTTOM, fill=tk.X, pady=(10, 0))
        ttk.Button(buttons, text=confirm_text, command=self._confirm).pack(
            side=tk.LEFT, padx=5)
        ttk.Button(buttons, text="取消", command=self._cancel).pack(side=tk.LEFT, padx=5)

        text_frame = ttk.Frame(main)
        text_frame.pack(fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(text_frame, orient=tk.VERTICAL)
        content = tk.Text(
            text_frame, wrap=tk.WORD, font=("Microsoft YaHei", 10),
            yscrollcommand=scrollbar.set, padx=8, pady=8,
        )
        scrollbar.config(command=content.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        content.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        content.insert("1.0", disclosure["message"])
        content.config(state=tk.DISABLED)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.grab_set()
        content.focus_set()

    def _confirm(self):
        self.confirmed = True
        self.destroy()

    def _cancel(self):
        self.confirmed = False
        self.destroy()

    def show(self):
        self.wait_window()
        return self.confirmed


class EmailDialog:
    """添加/编辑单个邮箱对话框"""
    
    def __init__(self, parent, email_data=None):
        self.result = None
        
        self.dialog = tk.Toplevel(parent)
        self.dialog.title("添加邮箱")
        self.dialog.geometry("450x280")
        self.dialog.resizable(False, False)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        
        # 居中显示
        self.dialog.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - 450) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 280) // 2
        self.dialog.geometry(f"+{x}+{y}")
        
        self._create_widgets(email_data)
    
    def _create_widgets(self, email_data):
        frame = ttk.Frame(self.dialog, padding="15")
        frame.pack(fill=tk.BOTH, expand=True)
        
        # 邮箱类型
        ttk.Label(frame, text="邮箱类型:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.provider_var = tk.StringVar(value="QQ邮箱")
        provider_combo = ttk.Combobox(frame, textvariable=self.provider_var, 
                                      values=list(EMAIL_PROVIDERS.keys()), state="readonly", width=35)
        provider_combo.grid(row=0, column=1, sticky=tk.EW, pady=5)
        
        # 发件邮箱
        ttk.Label(frame, text="发件邮箱:").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.sender_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.sender_var, width=38).grid(row=1, column=1, sticky=tk.EW, pady=5)
        
        # 授权码
        ttk.Label(frame, text="SMTP授权码:").grid(row=2, column=0, sticky=tk.W, pady=5)
        self.password_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.password_var, width=38, show="*").grid(row=2, column=1, sticky=tk.EW, pady=5)
        
        # 收件邮箱
        ttk.Label(frame, text="收件邮箱:").grid(row=3, column=0, sticky=tk.W, pady=5)
        self.receiver_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.receiver_var, width=38).grid(row=3, column=1, sticky=tk.EW, pady=5)
        
        ttk.Label(frame, text="提示: 可以和发件邮箱相同", foreground="gray").grid(row=4, column=1, sticky=tk.W)
        
        # 按钮
        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=5, column=0, columnspan=2, pady=20)
        
        ttk.Button(btn_frame, text="确定", command=self._on_ok, width=12).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="取消", command=self._on_cancel, width=12).pack(side=tk.LEFT, padx=10)
        
        # 填充已有数据
        if email_data:
            self.provider_var.set(email_data.get('provider', 'QQ邮箱'))
            self.sender_var.set(email_data.get('sender', ''))
            self.password_var.set(email_data.get('password', ''))
            self.receiver_var.set(email_data.get('receiver', ''))
    
    def _on_ok(self):
        if not self.sender_var.get().strip():
            messagebox.showerror("错误", "请输入发件邮箱")
            return
        if not self.password_var.get().strip():
            messagebox.showerror("错误", "请输入SMTP授权码")
            return
        if not self.receiver_var.get().strip():
            messagebox.showerror("错误", "请输入收件邮箱")
            return
        
        provider = self.provider_var.get()
        provider_config = EMAIL_PROVIDERS.get(provider, EMAIL_PROVIDERS["QQ邮箱"])
        
        self.result = {
            'provider': provider,
            'nickname': provider,  # 使用邮箱类型作为昵称
            'smtp_server': provider_config['smtp_server'],
            'smtp_port': provider_config['smtp_port'],
            'sender': self.sender_var.get().strip(),
            'password': self.password_var.get(),
            'receiver': self.receiver_var.get().strip(),
            'use_ssl': True if provider_config['smtp_port'] == 465 else False,
        }
        self.dialog.destroy()
    
    def _on_cancel(self):
        self.dialog.destroy()
    
    def show(self):
        self.dialog.wait_window()
        return self.result


class CustomSiteDialog:
    """添加/编辑自定义网站对话框"""
    
    def __init__(self, parent, site_data=None):
        self.result = None
        
        self.dialog = tk.Toplevel(parent)
        self.dialog.title("自定义网站")
        self.dialog.geometry("400x200")
        self.dialog.resizable(False, False)
        self.dialog.transient(parent)
        self.dialog.grab_set()
        
        # 居中
        self.dialog.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - 400) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 200) // 2
        self.dialog.geometry(f"+{x}+{y}")
        
        self._create_widgets(site_data)
        
    def _create_widgets(self, site_data):
        frame = ttk.Frame(self.dialog, padding="20")
        frame.pack(fill=tk.BOTH, expand=True)
        
        # 网站名称
        ttk.Label(frame, text="网站名称:").grid(row=0, column=0, sticky=tk.W, pady=10)
        self.name_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.name_var, width=30).grid(row=0, column=1, sticky=tk.EW, pady=10)
        
        # 网址
        ttk.Label(frame, text="列表页URL:").grid(row=1, column=0, sticky=tk.W, pady=10)
        self.url_var = tk.StringVar()
        ttk.Entry(frame, textvariable=self.url_var, width=30).grid(row=1, column=1, sticky=tk.EW, pady=10)
        
        # 按钮
        btn_frame = ttk.Frame(frame)
        btn_frame.grid(row=2, column=0, columnspan=2, pady=20)
        ttk.Button(btn_frame, text="确定", command=self._on_ok).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="取消", command=self.dialog.destroy).pack(side=tk.LEFT, padx=10)
        
        if site_data:
            self.name_var.set(site_data.get('name', ''))
            self.url_var.set(site_data.get('url', ''))
            
    def _on_ok(self):
        name = self.name_var.get().strip()
        url = self.url_var.get().strip()
        
        if not name:
            messagebox.showerror("错误", "请输入网站名称")
            return
        if not url:
            messagebox.showerror("错误", "请输入网址")
            return
        if not url.startswith(('http://', 'https://')):
            messagebox.showerror("错误", "网址必须以 http:// 或 https:// 开头")
            return
            
        self.result = {'name': name, 'url': url}
        self.dialog.destroy()
        
    def show(self):
        self.dialog.wait_window()
        return self.result


class EmailConfigDialog(tk.Toplevel):
    """邮箱配置管理对话框 - 管理多个邮箱"""
    
    def __init__(self, parent, email_configs: List[Dict] = None, application=None,
                 on_tested=None):
        super().__init__(parent)
        self.application = application
        self.on_tested = on_tested or (lambda: None)
        self.title("📧 邮箱通知配置")
        self.geometry("550x500")
        self.resizable(False, True)
        self.transient(parent)
        self.grab_set()
        
        self.email_configs = [cfg.copy() for cfg in email_configs] if email_configs else []
        self.result = None
        
        x = parent.winfo_x() + (parent.winfo_width() - 550) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 500) // 2
        self.geometry(f"+{x}+{y}")
        
        self._create_widgets()
        self._update_listbox()
    
    def _create_widgets(self):
        main = ttk.Frame(self, padding=20)
        main.pack(fill=tk.BOTH, expand=True)
        
        ttk.Label(main, text="支持配置多个邮箱账户，发现新信息时会同时发送到所有邮箱", 
                  foreground="gray").pack(pady=5)
        
        # 邮箱列表
        list_frame = ttk.LabelFrame(main, text="已配置的邮箱", padding=10)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=10)
        
        self.email_listbox = tk.Listbox(list_frame, height=8, font=("Consolas", 10))
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.email_listbox.yview)
        self.email_listbox.config(yscrollcommand=scrollbar.set)
        self.email_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        # 操作按钮
        btn_row = ttk.Frame(main)
        btn_row.pack(fill=tk.X, pady=10)
        ttk.Button(btn_row, text="➕ 添加邮箱", command=self._add).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_row, text="✏️ 编辑", command=self._edit).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_row, text="❌ 删除", command=self._delete).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_row, text="📧 测试发送", command=self._test).pack(side=tk.LEFT, padx=5)
        
        # 底部按钮
        bottom_frame = ttk.Frame(main)
        bottom_frame.pack(pady=10)
        ttk.Button(bottom_frame, text="保存", command=self._save).pack(side=tk.LEFT, padx=10)
        ttk.Button(bottom_frame, text="取消", command=self.destroy).pack(side=tk.LEFT, padx=10)
    
    def _update_listbox(self):
        self.email_listbox.delete(0, tk.END)
        for cfg in self.email_configs:
            nickname = cfg.get('nickname', '未命名')
            receiver = cfg.get('receiver', cfg.get('username', ''))
            self.email_listbox.insert(tk.END, f"{nickname}: {receiver}")
    
    def _add(self):
        dialog = EmailDialog(self)
        result = dialog.show()
        if result:
            self.email_configs.append(result)
            self._update_listbox()
    
    def _edit(self):
        sel = self.email_listbox.curselection()
        if not sel:
            messagebox.showwarning("提示", "请先选择要编辑的邮箱")
            return
        idx = sel[0]
        dialog = EmailDialog(self, self.email_configs[idx])
        result = dialog.show()
        if result:
            self.email_configs[idx] = result
            self._update_listbox()
    
    def _delete(self):
        sel = self.email_listbox.curselection()
        if not sel:
            messagebox.showwarning("提示", "请先选择要删除的邮箱")
            return
        if messagebox.askyesno("确认", "确定要删除这个邮箱配置吗?"):
            del self.email_configs[sel[0]]
            self._update_listbox()
    
    def _test(self):
        sel = self.email_listbox.curselection()
        if not sel:
            messagebox.showwarning("提示", "请先选择要测试的邮箱")
            return
        cfg = self.email_configs[sel[0]]
        if self.application is None:
            messagebox.showerror("未发送", "桌面 Module 未提供，未创建邮件请求")
            return
        try:
            result = _run_notification_test(
                self.application, "email", cfg, parent=self)
            if result is None:
                return
            self.on_tested()
            if result["ok"]:
                messagebox.showinfo(result["status_label"], result["message"])
            else:
                messagebox.showerror("失败", result["message"])
        except Exception as error:
            safe = redact_text(str(error), [cfg.get("password", "")])
            messagebox.showerror("错误", f"发送异常: {safe}")

    def _save(self):
        self.result = self.email_configs
        self.destroy()

class SMSConfigDialog(tk.Toplevel):
    """短信配置对话框 - 仅API配置，手机号在联系人中配置"""
    def __init__(self, parent, config: Dict[str, Any], application=None, on_tested=None):
        super().__init__(parent)
        self.application = application
        self.on_tested = on_tested or (lambda: None)
        self.title("📱 短信API配置")
        self.geometry("500x450")
        self.resizable(False, True)
        self.config = config.copy() if config else {}
        self.result = None
        
        self._create_widgets()
        self._load_config()
        
        # 居中显示
        self.transient(parent)
        self.grab_set()
        
        # 居中
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - 500) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 450) // 2
        self.geometry(f"+{x}+{y}")
        
    def _create_widgets(self):
        # 使用Canvas实现滚动
        canvas = tk.Canvas(self, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        main_frame = ttk.Frame(canvas, padding="20")
        
        main_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=main_frame, anchor="nw", width=480)
        canvas.configure(yscrollcommand=scrollbar.set)
        
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)
        
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # 服务商选择
        ttk.Label(main_frame, text="选择服务商:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.provider_var = tk.StringVar(value="aliyun")
        provider_cb = ttk.Combobox(main_frame, textvariable=self.provider_var, 
                                 values=["aliyun", "tencent"], state="readonly")
        provider_cb.grid(row=0, column=1, sticky=tk.EW, pady=5)
        provider_cb.bind("<<ComboboxSelected>>", self._on_provider_change)
        
        # 阿里云配置区域
        self.aliyun_frame = ttk.LabelFrame(main_frame, text="阿里云配置", padding="10")
        self.aliyun_frame.grid(row=1, column=0, columnspan=2, sticky=tk.EW, pady=10)
        
        ttk.Label(self.aliyun_frame, text="AccessKey ID:").grid(row=0, column=0, sticky=tk.W)
        self.aliyun_ak_var = tk.StringVar()
        ttk.Entry(self.aliyun_frame, textvariable=self.aliyun_ak_var, width=40).grid(row=0, column=1, pady=5)
        
        ttk.Label(self.aliyun_frame, text="AccessKey Secret:").grid(row=1, column=0, sticky=tk.W)
        self.aliyun_sk_var = tk.StringVar()
        ttk.Entry(self.aliyun_frame, textvariable=self.aliyun_sk_var, show="*", width=40).grid(row=1, column=1, pady=5)
        
        ttk.Label(self.aliyun_frame, text="短信签名:").grid(row=2, column=0, sticky=tk.W)
        self.aliyun_sign_var = tk.StringVar()
        ttk.Entry(self.aliyun_frame, textvariable=self.aliyun_sign_var, width=40).grid(row=2, column=1, pady=5)
        
        ttk.Label(self.aliyun_frame, text="模板CODE:").grid(row=3, column=0, sticky=tk.W)
        self.aliyun_tpl_var = tk.StringVar()
        ttk.Entry(self.aliyun_frame, textvariable=self.aliyun_tpl_var, width=40).grid(row=3, column=1, pady=5)
        
        # 腾讯云配置区域
        self.tencent_frame = ttk.LabelFrame(main_frame, text="腾讯云配置", padding="10")
        self.tencent_frame.grid(row=2, column=0, columnspan=2, sticky=tk.EW, pady=10)
        
        ttk.Label(self.tencent_frame, text="SecretId:").grid(row=0, column=0, sticky=tk.W)
        self.tencent_sid_var = tk.StringVar()
        ttk.Entry(self.tencent_frame, textvariable=self.tencent_sid_var, width=40).grid(row=0, column=1, pady=5)
        
        ttk.Label(self.tencent_frame, text="SecretKey:").grid(row=1, column=0, sticky=tk.W)
        self.tencent_skey_var = tk.StringVar()
        ttk.Entry(self.tencent_frame, textvariable=self.tencent_skey_var, show="*", width=40).grid(row=1, column=1, pady=5)
        
        ttk.Label(self.tencent_frame, text="应用ID (AppId):").grid(row=2, column=0, sticky=tk.W)
        self.tencent_appid_var = tk.StringVar()
        ttk.Entry(self.tencent_frame, textvariable=self.tencent_appid_var, width=40).grid(row=2, column=1, pady=5)
        
        ttk.Label(self.tencent_frame, text="短信签名:").grid(row=3, column=0, sticky=tk.W)
        self.tencent_sign_var = tk.StringVar()
        ttk.Entry(self.tencent_frame, textvariable=self.tencent_sign_var, width=40).grid(row=3, column=1, pady=5)
        
        ttk.Label(self.tencent_frame, text="模板ID:").grid(row=4, column=0, sticky=tk.W)
        self.tencent_tpl_var = tk.StringVar()
        ttk.Entry(self.tencent_frame, textvariable=self.tencent_tpl_var, width=40).grid(row=4, column=1, pady=5)
        
        # 按钮区域
        btn_frame = ttk.Frame(main_frame)
        btn_frame.grid(row=3, column=0, columnspan=2, pady=20)
        
        ttk.Button(btn_frame, text="💾 保存配置", command=self._save).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="📨 测试发送", command=self._test_send).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="取消", command=self.destroy).pack(side=tk.LEFT, padx=10)
        
        # 说明
        ttk.Label(main_frame, text="💡 手机号请在联系人设置中配置", foreground="gray").grid(row=4, column=0, columnspan=2, pady=5)
        
        self._on_provider_change(None)

    def _on_provider_change(self, event):
        provider = self.provider_var.get()
        if provider == "aliyun":
            self.aliyun_frame.grid()
            self.tencent_frame.grid_remove()
        else:
            self.aliyun_frame.grid_remove()
            self.tencent_frame.grid()
            
    def _load_config(self):
        self.provider_var.set(self.config.get('provider', 'aliyun'))
        
        self.aliyun_ak_var.set(self.config.get('access_key_id', ''))
        self.aliyun_sk_var.set(self.config.get('access_key_secret', ''))
        self.aliyun_sign_var.set(self.config.get('sign_name', ''))
        self.aliyun_tpl_var.set(self.config.get('template_code', ''))
        
        self.tencent_sid_var.set(self.config.get('secret_id', ''))
        self.tencent_skey_var.set(self.config.get('secret_key', ''))
        self.tencent_appid_var.set(self.config.get('app_id', ''))
        if self.config.get('provider') == 'tencent':
            self.tencent_sign_var.set(self.config.get('sign_name', ''))
            self.tencent_tpl_var.set(self.config.get('template_id', ''))
        
        self._on_provider_change(None)
            
    def _get_current_config(self):
        provider = self.provider_var.get()
        cfg = {'provider': provider}
        
        if provider == 'aliyun':
            cfg.update({
                'access_key_id': self.aliyun_ak_var.get().strip(),
                'access_key_secret': self.aliyun_sk_var.get().strip(),
                'sign_name': self.aliyun_sign_var.get().strip(),
                'template_code': self.aliyun_tpl_var.get().strip()
            })
        else:
            cfg.update({
                'secret_id': self.tencent_sid_var.get().strip(),
                'secret_key': self.tencent_skey_var.get().strip(),
                'app_id': self.tencent_appid_var.get().strip(),
                'sign_name': self.tencent_sign_var.get().strip(),
                'template_id': self.tencent_tpl_var.get().strip()
            })
        return cfg

    def _save(self):
        self.result = self._get_current_config()
        self.destroy()
        
    def _test_send(self):
        test_phone = simpledialog.askstring("测试发送", "请输入接收测试短信的手机号:", parent=self)
        if not test_phone:
            return
        cfg = self._get_current_config()
        if cfg.get('provider') == 'aliyun':
            if not cfg.get('access_key_id') or not cfg.get('access_key_secret'):
                messagebox.showerror("错误", "请填写 AccessKey ID 和 Secret")
                return
            if not cfg.get('sign_name') or not cfg.get('template_code'):
                messagebox.showerror("错误", "请填写短信签名和模板CODE")
                return
        if self.application is None:
            messagebox.showerror("未发送", "桌面 Module 未提供，未创建短信请求")
            return
        try:
            result = _run_notification_test(
                self.application, "sms", cfg, test_phone, parent=self)
            if result is None:
                return
            self.on_tested()
            if result["ok"]:
                messagebox.showinfo(result["status_label"], result["message"])
            else:
                messagebox.showerror("失败", result["message"])
        except Exception as error:
            safe = redact_text(str(error), [str(value) for value in cfg.values()])
            messagebox.showerror("错误", f"发送异常:\n{safe}")


class WeChatConfigDialog(tk.Toplevel):
    """微信配置对话框"""
    
    def __init__(self, parent, config: Dict[str, Any], application=None, on_tested=None):
        super().__init__(parent)
        self.application = application
        self.on_tested = on_tested or (lambda: None)
        self.title("💬 微信通知配置")
        self.geometry("480x380")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        
        self.config = config.copy() if config else {}
        self.result = None
        
        x = parent.winfo_x() + (parent.winfo_width() - 480) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 380) // 2
        self.geometry(f"+{x}+{y}")
        
        self._create_widgets()
        self._load_config()
    
    def _create_widgets(self):
        main = ttk.Frame(self, padding=20)
        main.pack(fill=tk.BOTH, expand=True)
        
        # 服务商选择
        ttk.Label(main, text="服务商:").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.provider_var = tk.StringVar(value="pushplus")
        self.provider_combo = ttk.Combobox(main, textvariable=self.provider_var, 
                                            values=["pushplus", "enterprise"], state="readonly", width=20)
        self.provider_combo.grid(row=0, column=1, sticky=tk.W, pady=5)
        self.provider_combo.bind("<<ComboboxSelected>>", self._on_provider_change)
        
        # PushPlus
        self.pushplus_frame = ttk.LabelFrame(main, text="PushPlus 配置", padding=10)
        self.pushplus_frame.grid(row=1, column=0, columnspan=2, sticky=tk.EW, pady=10)
        
        ttk.Label(self.pushplus_frame, text="Token:").grid(row=0, column=0, sticky=tk.W)
        self.token_var = tk.StringVar()
        ttk.Entry(self.pushplus_frame, textvariable=self.token_var, width=40).grid(row=0, column=1, padx=5)
        ttk.Label(self.pushplus_frame, text="(在 pushplus.plus 获取)", foreground="gray").grid(row=1, column=1, sticky=tk.W)
        
        # 企业微信
        self.enterprise_frame = ttk.LabelFrame(main, text="企业微信 Webhook", padding=10)
        self.enterprise_frame.grid(row=2, column=0, columnspan=2, sticky=tk.EW, pady=10)
        
        ttk.Label(self.enterprise_frame, text="Webhook URL:").grid(row=0, column=0, sticky=tk.W)
        self.webhook_var = tk.StringVar()
        ttk.Entry(self.enterprise_frame, textvariable=self.webhook_var, width=40).grid(row=0, column=1, padx=5)
        
        # 按钮
        btn_frame = ttk.Frame(main)
        btn_frame.grid(row=3, column=0, columnspan=2, pady=20)
        ttk.Button(btn_frame, text="保存", command=self._save).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="测试发送", command=self._test_send).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="取消", command=self.destroy).pack(side=tk.LEFT, padx=10)
        
        self._on_provider_change(None)
    
    def _on_provider_change(self, event):
        if self.provider_var.get() == "pushplus":
            self.pushplus_frame.grid()
            self.enterprise_frame.grid_remove()
        else:
            self.pushplus_frame.grid_remove()
            self.enterprise_frame.grid()
    
    def _load_config(self):
        self.provider_var.set(self.config.get('provider', 'pushplus'))
        self.token_var.set(self.config.get('token', ''))
        self.webhook_var.set(self.config.get('webhook_url', ''))
        self._on_provider_change(None)
    
    def _save(self):
        self.result = {
            'provider': self.provider_var.get(),
            'token': self.token_var.get(),
            'webhook_url': self.webhook_var.get()
        }
        self.destroy()
    
    def _test_send(self):
        config = {
            'provider': self.provider_var.get(),
            'token': self.token_var.get(),
            'webhook_url': self.webhook_var.get(),
        }
        if self.application is None:
            messagebox.showerror("未发送", "桌面 Module 未提供，未创建微信请求")
            return
        try:
            result = _run_notification_test(
                self.application, "wechat", config, parent=self)
            if result is None:
                return
            self.on_tested()
            if result["ok"]:
                messagebox.showinfo(result["status_label"], result["message"])
            else:
                messagebox.showerror("失败", result["message"])
        except Exception as error:
            safe = redact_text(str(error), [self.token_var.get(), self.webhook_var.get()])
            messagebox.showerror("错误", f"发送异常: {safe}")


class VoiceConfigDialog(tk.Toplevel):
    """语音电话配置对话框 - 仅API配置，手机号在联系人中配置"""
    
    def __init__(self, parent, config: Dict[str, Any], application=None, on_tested=None):
        super().__init__(parent)
        self.application = application
        self.on_tested = on_tested or (lambda: None)
        self.title("📞 语音API配置")
        self.geometry("500x400")
        self.resizable(False, True)
        self.transient(parent)
        self.grab_set()
        
        self.config = config.copy() if config else {}
        self.result = None
        
        x = parent.winfo_x() + (parent.winfo_width() - 500) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 400) // 2
        self.geometry(f"+{x}+{y}")
        
        self._create_widgets()
        self._load_config()
    
    def _create_widgets(self):
        # 使用Canvas实现滚动
        canvas = tk.Canvas(self, highlightthickness=0)
        scrollbar = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        main = ttk.Frame(canvas, padding=20)
        
        main.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=main, anchor="nw", width=480)
        canvas.configure(yscrollcommand=scrollbar.set)
        
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)
        
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        ttk.Label(main, text="⚠️ 语音电话会产生费用，请确保阿里云账户有余额", 
                  foreground="orange").pack(pady=10)
        
        # 阿里云配置
        aliyun_frame = ttk.LabelFrame(main, text="阿里云语音服务", padding=10)
        aliyun_frame.pack(fill=tk.X, pady=10)
        
        row1 = ttk.Frame(aliyun_frame)
        row1.pack(fill=tk.X, pady=3)
        ttk.Label(row1, text="AccessKey ID:", width=15).pack(side=tk.LEFT)
        self.akid_var = tk.StringVar()
        ttk.Entry(row1, textvariable=self.akid_var, width=30).pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        row2 = ttk.Frame(aliyun_frame)
        row2.pack(fill=tk.X, pady=3)
        ttk.Label(row2, text="AccessKey Secret:", width=15).pack(side=tk.LEFT)
        self.aksecret_var = tk.StringVar()
        ttk.Entry(row2, textvariable=self.aksecret_var, width=30, show="*").pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        row3 = ttk.Frame(aliyun_frame)
        row3.pack(fill=tk.X, pady=3)
        ttk.Label(row3, text="被叫显号:", width=15).pack(side=tk.LEFT)
        self.show_number_var = tk.StringVar()
        ttk.Entry(row3, textvariable=self.show_number_var, width=30).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(aliyun_frame, text="(可选，公共模式留空；专属模式填阿里云分配的号码)", foreground="gray").pack(anchor=tk.W)
        
        row4 = ttk.Frame(aliyun_frame)
        row4.pack(fill=tk.X, pady=3)
        ttk.Label(row4, text="TTS模板ID:", width=15).pack(side=tk.LEFT)
        self.tts_code_var = tk.StringVar()
        ttk.Entry(row4, textvariable=self.tts_code_var, width=30).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Label(aliyun_frame, text="模板示例: 您有${count}条新招标信息，来源${source}", 
                  foreground="gray").pack(anchor=tk.W)
        
        # 说明
        ttk.Label(main, text="💡 手机号请在联系人设置中配置", foreground="gray").pack(pady=10)
        
        # 底部按钮
        btn_frame = ttk.Frame(main)
        btn_frame.pack(pady=20)
        ttk.Button(btn_frame, text="保存", command=self._save).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="测试呼叫", command=self._test_call).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="取消", command=self.destroy).pack(side=tk.LEFT, padx=10)
    
    def _load_config(self):
        self.akid_var.set(self.config.get('access_key_id', ''))
        self.aksecret_var.set(self.config.get('access_key_secret', ''))
        self.show_number_var.set(self.config.get('called_show_number', ''))
        self.tts_code_var.set(self.config.get('tts_code', 'TTS_328620027'))
    
    def _save(self):
        self.result = {
            'provider': 'aliyun',
            'access_key_id': self.akid_var.get(),
            'access_key_secret': self.aksecret_var.get(),
            'called_show_number': self.show_number_var.get(),
            'tts_code': self.tts_code_var.get()
        }
        self.destroy()
    
    def _test_call(self):
        test_phone = simpledialog.askstring("测试呼叫", "请输入测试手机号:", parent=self)
        if not test_phone:
            return
        config = {
            'provider': 'aliyun',
            'access_key_id': self.akid_var.get(),
            'access_key_secret': self.aksecret_var.get(),
            'called_show_number': self.show_number_var.get(),
            'tts_code': self.tts_code_var.get(),
        }
        if self.application is None:
            messagebox.showerror("未发送", "桌面 Module 未提供，未创建语音请求")
            return
        try:
            result = _run_notification_test(
                self.application, "voice", config, test_phone, parent=self)
            if result is None:
                return
            self.on_tested()
            if result["ok"]:
                messagebox.showinfo(result["status_label"], result["message"])
            else:
                messagebox.showerror("失败", result["message"])
        except Exception as error:
            safe = redact_text(str(error), [self.akid_var.get(), self.aksecret_var.get()])
            messagebox.showerror("错误", f"呼叫异常: {safe}")


class SiteManagerDialog:
    """网站管理对话框"""
    
    def __init__(self, parent, enabled_sites, custom_sites):
        self.result = None
        self.enabled_sites = set(enabled_sites)
        self.custom_sites = list(custom_sites) # copy
        
        self.dialog = tk.Toplevel(parent)
        self.dialog.title("网站源管理")
        self.dialog.geometry("600x500")
        self.dialog.transient(parent)
        self.dialog.grab_set()
        
        # 居中
        self.dialog.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - 600) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 500) // 2
        self.dialog.geometry(f"+{x}+{y}")
        
        self._create_widgets()
        
    def _create_widgets(self):
        notebook = ttk.Notebook(self.dialog)

        # 先为底部关键操作保留空间；高 DPI 下 Notebook 只能使用剩余区域。
        # 内置列表和自定义列表均已有滚动条，不能挤压保存/取消按钮。
        btn_frame = ttk.Frame(self.dialog, padding="10")
        btn_frame.pack(side=tk.BOTTOM, fill=tk.X)
        notebook.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        # Tab 1: 内置网站
        self._create_builtin_tab(notebook)
        
        # Tab 2: 自定义网站
        self._create_custom_tab(notebook)
        
        ttk.Button(btn_frame, text="保存并关闭", command=self._on_save).pack(side=tk.RIGHT, padx=10)
        ttk.Button(btn_frame, text="取消", command=self.dialog.destroy).pack(side=tk.RIGHT, padx=10)
        
    def _create_builtin_tab(self, notebook):
        frame = ttk.Frame(notebook, padding="10")
        notebook.add(frame, text="内置网站")
        
        # 获取所有内置爬虫
        try:
            all_crawlers = get_all_crawlers()
        except Exception as e:
            # 尝试在父窗口记录日志（如果父窗口有log方法）
            # 这里我们只能打印到控制台或者弹窗
            messagebox.showerror("错误", f"无法加载内置网站: {e}")
            all_crawlers = {}
            
        # 滚动区域
        canvas = tk.Canvas(frame)
        scrollbar = ttk.Scrollbar(frame, orient="vertical", command=canvas.yview)
        scrollable_frame = ttk.Frame(canvas)
        
        scrollable_frame.bind(
            "<Configure>",
            lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        
        canvas.create_window((0, 0), window=scrollable_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        
        # 网站列表
        self.builtin_vars = {}
        
        # 网站中文名映射 - 电力能源行业招标平台
        site_names = {
            'chinabidding': '中国采购与招标网',
            'dlzb': '中国电力招标网',
            'chinabiddingcc': '中国采购招标网',
            'gdtzb': '国电投招标网',
            'cpeinet': '中国电力设备信息网',
            'espic': '电能e招采',
            'chng': '华能集团电子商务平台',
            'powerchina': '中国电建采购电子商务平台',
            'powerchina_bid': '中国电建采购招标数智化平台',
            'powerchina_ec': '中国电建设备物资集中采购平台',
            'powerchina_scm': '中国电建供应链云服务平台',
            'powerchina_idx': '中国电建承包商管理系统',
            'powerchina_nw': '中国电建西北勘测设计研究院',
            'ceec': '中国能建电子采购平台',
            'chdtp': '中国华电电子商务平台',
            'chec_gys': '中国华电科工供应商填报系统',
            'chinazbcg': '中国招投标信息网',
            'cdt': '中国大唐电子商务平台',
            'ebidding': '国义招标',
            'neep': '国家能源e购',
            'ceic': '国家能源集团生态协作平台',
            'sgcc': '国家电网电子商务平台',
            'cecep': '中国节能环保电子采购平台',
            'gdg': '广州发展集团电子采购平台',
            'crpower': '华润电力',
            'crc': '华润集团守正电子招标采购平台',
            'longi': '隆基股份SRM系统',
            'cgnpc': '中广核电子商务平台',
            'dongfang': '东方电气',
            'zjycgzx': '浙江云采购中心',
            'ctg': '中国三峡电子采购平台',
            'sdicc': '国投集团电子采购平台',
            'csg': '中国南方电网供应链服务平台',
            'sgccetp': '国网电子商务平台电工交易专区',
            'powerbeijing': '北京京能电子商务平台',
            'ccccltd': '中交集团供应链管理系统',
            'jchc': '江苏交通控股',
            'minmetals': '中国五矿集团供应链管理平台',
            'sunwoda': '欣旺达SRM',
            'cnbm': '中国建材集团采购平台',
            'hghn': '华光环能数字化采购管理平台',
            'xcmg': '徐工全球数字化供应链系统平台',
            'xinecai': '安天智采',
            'ariba': '远景SAP系统',
            'faw': '中国一汽电子招标采购交易平台'
        }
        
        for key, name in site_names.items():
            var = tk.BooleanVar(value=key in self.enabled_sites)
            self.builtin_vars[key] = var
            
            cb = ttk.Checkbutton(scrollable_frame, text=f"{name}", variable=var)
            cb.pack(anchor=tk.W, pady=2)
        
        # 全选/取消全选按钮 (放在列表上方)
        btn_frame = ttk.Frame(frame)
        btn_frame.pack(fill=tk.X, pady=(0, 10))
        
        def select_all():
            for var in self.builtin_vars.values():
                var.set(True)
        
        def deselect_all():
            for var in self.builtin_vars.values():
                var.set(False)
        
        ttk.Button(btn_frame, text="✅ 全选", command=select_all).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="❌ 取消全选", command=deselect_all).pack(side=tk.LEFT, padx=5)
            
        canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        
    def _create_custom_tab(self, notebook):
        frame = ttk.Frame(notebook, padding="10")
        notebook.add(frame, text="自定义网站")
        
        # 列表
        list_frame = ttk.Frame(frame)
        list_frame.pack(fill=tk.BOTH, expand=True)
        
        self.custom_listbox = tk.Listbox(list_frame, height=10)
        self.custom_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        scrollbar = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.custom_listbox.yview)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.custom_listbox.config(yscrollcommand=scrollbar.set)
        
        # 按钮
        btn_frame = ttk.Frame(frame, padding="5")
        btn_frame.pack(fill=tk.X)
        
        ttk.Button(btn_frame, text="➕ 添加", command=self._add_custom).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="✏️ 编辑", command=self._edit_custom).pack(side=tk.LEFT, padx=5)
        ttk.Button(btn_frame, text="❌ 删除", command=self._del_custom).pack(side=tk.LEFT, padx=5)
        
        self._update_custom_list()
        
    def _update_custom_list(self):
        self.custom_listbox.delete(0, tk.END)
        for site in self.custom_sites:
            self.custom_listbox.insert(tk.END, f"{site['name']} - {site['url']}")
            
    def _add_custom(self):
        dialog = CustomSiteDialog(self.dialog)
        result = dialog.show()
        if result:
            self.custom_sites.append(result)
            self._update_custom_list()
            
    def _edit_custom(self):
        sel = self.custom_listbox.curselection()
        if not sel: return
        idx = sel[0]
        
        dialog = CustomSiteDialog(self.dialog, self.custom_sites[idx])
        result = dialog.show()
        if result:
            self.custom_sites[idx] = result
            self._update_custom_list()
            
    def _del_custom(self):
        sel = self.custom_listbox.curselection()
        if not sel: return
        if messagebox.askyesno("确认", "确定删除该网站？"):
            del self.custom_sites[sel[0]]
            self._update_custom_list()
            
    def _on_save(self):
        # 收集启用的内置网站
        new_enabled = []
        for key, var in self.builtin_vars.items():
            if var.get():
                new_enabled.append(key)
                
        self.result = {
            'enabled_sites': new_enabled,
            'custom_sites': self.custom_sites
        }
        self.dialog.destroy()
        
    def show(self):
        self.dialog.wait_window()
        return self.result


class ContactConfigDialog(tk.Toplevel):
    """联系人配置对话框 - 添加/编辑联系人"""
    
    def __init__(self, parent, contact_data=None):
        super().__init__(parent)
        self.result = None
        self.contact_data = contact_data or {}
        
        self.title("编辑联系人" if contact_data else "添加联系人")
        self.geometry("500x550")
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        
        self._create_widgets()
        self._load_data()
        
        # 居中显示
        self.update_idletasks()
        x = parent.winfo_x() + (parent.winfo_width() - self.winfo_width()) // 2
        y = parent.winfo_y() + (parent.winfo_height() - self.winfo_height()) // 2
        self.geometry(f"+{x}+{y}")
    
    def _create_widgets(self):
        main = ttk.Frame(self, padding="15")
        main.pack(fill=tk.BOTH, expand=True)
        
        # 基本信息
        ttk.Label(main, text="👤 基本信息", font=('微软雅黑', 10, 'bold')).pack(anchor=tk.W)
        basic_frame = ttk.Frame(main)
        basic_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(basic_frame, text="姓名*:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self.name_var = tk.StringVar()
        ttk.Entry(basic_frame, textvariable=self.name_var, width=30).grid(row=0, column=1, sticky=tk.W, pady=2)
        
        ttk.Separator(main, orient='horizontal').pack(fill=tk.X, pady=10)
        
        # 邮箱配置
        ttk.Label(main, text="📧 邮箱配置 (可选)", font=('微软雅黑', 10, 'bold')).pack(anchor=tk.W)
        email_frame = ttk.Frame(main)
        email_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(email_frame, text="邮箱地址:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self.email_var = tk.StringVar()
        ttk.Entry(email_frame, textvariable=self.email_var, width=35).grid(row=0, column=1, sticky=tk.W, pady=2)
        
        ttk.Label(email_frame, text="邮箱类型:").grid(row=1, column=0, sticky=tk.W, pady=2)
        self.provider_var = tk.StringVar(value="QQ邮箱")
        provider_combo = ttk.Combobox(email_frame, textvariable=self.provider_var, 
                                       values=list(EMAIL_PROVIDERS.keys()), width=15, state='readonly')
        provider_combo.grid(row=1, column=1, sticky=tk.W, pady=2)
        
        ttk.Label(email_frame, text="授权码:").grid(row=2, column=0, sticky=tk.W, pady=2)
        self.password_var = tk.StringVar()
        ttk.Entry(email_frame, textvariable=self.password_var, show="*", width=35).grid(row=2, column=1, sticky=tk.W, pady=2)
        
        ttk.Separator(main, orient='horizontal').pack(fill=tk.X, pady=10)
        
        # 手机号配置
        ttk.Label(main, text="📱 手机号 (可选，用于短信和语音通知)", font=('微软雅黑', 10, 'bold')).pack(anchor=tk.W)
        phone_frame = ttk.Frame(main)
        phone_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(phone_frame, text="手机号:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self.phone_var = tk.StringVar()
        ttk.Entry(phone_frame, textvariable=self.phone_var, width=20).grid(row=0, column=1, sticky=tk.W, pady=2)
        
        ttk.Separator(main, orient='horizontal').pack(fill=tk.X, pady=10)
        
        # 微信配置
        ttk.Label(main, text="💬 微信通知 (可选，PushPlus)", font=('微软雅黑', 10, 'bold')).pack(anchor=tk.W)
        wechat_frame = ttk.Frame(main)
        wechat_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(wechat_frame, text="Token:").grid(row=0, column=0, sticky=tk.W, pady=2)
        self.wechat_token_var = tk.StringVar()
        ttk.Entry(wechat_frame, textvariable=self.wechat_token_var, width=40).grid(row=0, column=1, sticky=tk.W, pady=2)
        
        ttk.Separator(main, orient='horizontal').pack(fill=tk.X, pady=10)
        
        # 启用状态
        self.enabled_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(main, text="启用此联系人的通知", variable=self.enabled_var).pack(anchor=tk.W, pady=5)
        
        # 按钮
        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill=tk.X, pady=15)
        ttk.Button(btn_frame, text="保存", command=self._on_save).pack(side=tk.RIGHT, padx=5)
        ttk.Button(btn_frame, text="取消", command=self.destroy).pack(side=tk.RIGHT)
    
    def _load_data(self):
        if self.contact_data:
            self.name_var.set(self.contact_data.get('name', ''))
            self.enabled_var.set(self.contact_data.get('enabled', True))
            self.phone_var.set(self.contact_data.get('phone', ''))
            self.wechat_token_var.set(self.contact_data.get('wechat_token', ''))
            
            email = self.contact_data.get('email', {})
            if email:
                self.email_var.set(email.get('address', ''))
                self.provider_var.set(email.get('provider', 'QQ邮箱'))
                self.password_var.set(email.get('password', ''))
    
    def _on_save(self):
        name = self.name_var.get().strip()
        if not name:
            messagebox.showerror("错误", "请输入联系人姓名")
            return
        
        # 构建邮箱配置
        email_config = None
        email_addr = self.email_var.get().strip()
        if email_addr:
            provider = self.provider_var.get()
            provider_config = EMAIL_PROVIDERS.get(provider, {})
            email_config = {
                'address': email_addr,
                'provider': provider,
                'smtp_server': provider_config.get('smtp_server', ''),
                'smtp_port': provider_config.get('smtp_port', 465),
                'password': self.password_var.get(),
                'use_ssl': True
            }
        
        self.result = {
            'name': name,
            'enabled': self.enabled_var.get(),
            'phone': self.phone_var.get().strip(),
            'wechat_token': self.wechat_token_var.get().strip(),
            'email': email_config
        }
        self.destroy()


class ThemeConfigDialog(tk.Toplevel):
    """主题配置对话框"""
    def __init__(self, parent, current_theme):
        super().__init__(parent)
        self.title("🎨 主题设置")
        self.geometry("500x600")
        self.resizable(False, True)
        self.transient(parent)
        self.grab_set()
        
        self.current_theme = current_theme.copy()
        self.result = None
        
        # 居中
        x = parent.winfo_x() + (parent.winfo_width() - 500) // 2
        y = parent.winfo_y() + (parent.winfo_height() - 600) // 2
        self.geometry(f"+{x}+{y}")
        
        self._create_widgets()
        
    def _create_widgets(self):
        main = ttk.Frame(self, padding="20")
        main.pack(fill=tk.BOTH, expand=True)
        
        # 模式选择
        ttk.Label(main, text="主题模式", font=("Microsoft YaHei", 12, "bold")).pack(anchor=tk.W, pady=(0, 10))
        
        self.mode_var = tk.StringVar(value=self.current_theme.get('mode', 'color'))
        
        mode_frame = ttk.Frame(main)
        mode_frame.pack(fill=tk.X, pady=5)
        
        ttk.Radiobutton(mode_frame, text="纯色模式", variable=self.mode_var, value="color", 
                       command=self._update_ui).pack(side=tk.LEFT, padx=10)
        ttk.Radiobutton(mode_frame, text="背景图模式", variable=self.mode_var, value="image", 
                       command=self._update_ui).pack(side=tk.LEFT, padx=10)
        
        ttk.Separator(main, orient='horizontal').pack(fill=tk.X, pady=15)
        
        # 颜色配置区域
        self.color_frame = ttk.LabelFrame(main, text="🎨 颜色自定义", padding="15")
        self.color_frame.pack(fill=tk.X, pady=5)
        
        self.colors = {
            'bg': tk.StringVar(value=self.current_theme.get('bg', '#1a1f2e')),
            'card': tk.StringVar(value=self.current_theme.get('card', '#242b3d')),
            'accent': tk.StringVar(value=self.current_theme.get('accent', '#4f8cff'))
        }
        
        self._create_color_picker(self.color_frame, "背景颜色:", 'bg', 0)
        self._create_color_picker(self.color_frame, "卡片颜色:", 'card', 1)
        self._create_color_picker(self.color_frame, "强调色:", 'accent', 2)
        
        # 图片配置区域
        self.image_frame = ttk.LabelFrame(main, text="🖼️ 背景图设置", padding="15")
        # 默认不显示，由 _update_ui 控制
        
        ttk.Label(self.image_frame, text="选择背景图片:").pack(anchor=tk.W)
        
        img_row = ttk.Frame(self.image_frame)
        img_row.pack(fill=tk.X, pady=5)
        
        self.image_path_var = tk.StringVar(value=self.current_theme.get('image_path', ''))
        ttk.Entry(img_row, textvariable=self.image_path_var).pack(side=tk.LEFT, fill=tk.X, expand=True)
        ttk.Button(img_row, text="浏览...", command=self._browse_image).pack(side=tk.LEFT, padx=5)
        
        ttk.Label(self.image_frame, text="透明度 (0.1-1.0):").pack(anchor=tk.W, pady=(10, 0))
        self.opacity_var = tk.DoubleVar(value=self.current_theme.get('opacity', 0.9))
        ttk.Scale(self.image_frame, from_=0.1, to=1.0, variable=self.opacity_var).pack(fill=tk.X)
        
        # 按钮
        btn_frame = ttk.Frame(main)
        btn_frame.pack(side=tk.BOTTOM, fill=tk.X, pady=20)
        
        ttk.Button(btn_frame, text="保存并应用", command=self._save).pack(side=tk.RIGHT, padx=5)
        ttk.Button(btn_frame, text="取消", command=self.destroy).pack(side=tk.RIGHT, padx=5)
        ttk.Button(btn_frame, text="恢复默认", command=self._restore_default).pack(side=tk.LEFT, padx=5)
        
        self._update_ui()
        
    def _create_color_picker(self, parent, label, key, row):
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky=tk.W, pady=5)
        
        preview = tk.Label(parent, width=5, bg=self.colors[key].get(), relief=tk.RIDGE)
        preview.grid(row=row, column=1, padx=5, pady=5)
        
        def pick_color():
            color = colorchooser.askcolor(color=self.colors[key].get(), title=f"选择{label}")[1]
            if color:
                self.colors[key].set(color)
                preview.config(bg=color)
                
        ttk.Button(parent, text="选择...", command=pick_color).grid(row=row, column=2, padx=5, pady=5)
        
    def _browse_image(self):
        path = filedialog.askopenfilename(
            title="选择背景图片",
            filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.gif;*.bmp")]
        )
        if path:
            self.image_path_var.set(path)
            
    def _update_ui(self):
        if self.mode_var.get() == "color":
            self.image_frame.pack_forget()
            self.color_frame.pack(fill=tk.X, pady=5)
        else:
            self.color_frame.pack_forget()
            self.image_frame.pack(fill=tk.X, pady=5)
            
    def _restore_default(self):
        if messagebox.askyesno("确认", "确定要恢复默认主题吗？"):
            self.result = {
                'mode': 'color',
                'bg': '#1a1f2e',
                'card': '#242b3d',
                'accent': '#4f8cff',
                'image_path': '',
                'opacity': 0.9
            }
            self.destroy()

    def _save(self):
        self.result = {
            'mode': self.mode_var.get(),
            'bg': self.colors['bg'].get(),
            'card': self.colors['card'].get(),
            'accent': self.colors['accent'].get(),
            'image_path': self.image_path_var.get(),
            'opacity': self.opacity_var.get()
        }
        self.destroy()

class UpdateDownloadConfirmation(tk.Toplevel):
    """只确认打开 Release 页面；不表示已经下载或安装。"""

    def __init__(self, parent, release_url, on_confirm):
        super().__init__(parent)
        self.title("确认打开下载页面")
        self.geometry("560x280")
        self.minsize(480, 240)
        self.resizable(True, True)
        self.transient(parent)
        main = ttk.Frame(self, padding=18)
        main.pack(fill=tk.BOTH, expand=True)
        buttons = ttk.Frame(main)
        buttons.pack(side=tk.BOTTOM, fill=tk.X, pady=(16, 0))
        ttk.Button(buttons, text="确认打开", command=lambda: self._confirm(on_confirm)).pack(
            side=tk.RIGHT, padx=6)
        ttk.Button(buttons, text="取消", command=self.destroy).pack(side=tk.RIGHT, padx=6)
        ttk.Label(
            main, text="是否使用系统浏览器打开发布方 Fork 的 Release 页面？",
            font=("Microsoft YaHei", 12, "bold"), wraplength=500, justify=tk.LEFT,
        ).pack(anchor=tk.W, fill=tk.X, pady=(0, 12))
        ttk.Label(
            main,
            text="本操作只打开下载入口，不会自动下载、安装或修改本机数据。\n" + release_url,
            wraplength=500, justify=tk.LEFT,
        ).pack(anchor=tk.W, fill=tk.X)

    def _confirm(self, callback):
        self.destroy()
        callback()


class UpdateDialog(tk.Toplevel):
    """中文手动更新窗口；结果和错误均由桌面 Module 提供。"""

    def __init__(self, parent, application, on_installer_launched=None):
        super().__init__(parent)
        self.application = application
        self.on_installer_launched = on_installer_launched
        self.result = None
        self.downloaded_installer = None
        self._installer_downloading = False
        self.confirmation = None
        self.title("检查更新")
        self.geometry("660x560")
        self.minsize(520, 420)
        self.resizable(True, True)
        self.transient(parent)
        main = ttk.Frame(self, padding=18)
        main.pack(fill=tk.BOTH, expand=True)

        # 操作区先固定在底部，说明再使用剩余空间，高缩放下按钮仍可达。
        buttons = ttk.Frame(main)
        buttons.pack(side=tk.BOTTOM, fill=tk.X, pady=(14, 0))
        self.download_button = ttk.Button(
            buttons, text="打开下载页面", command=self._ask_download_consent)
        self.installer_button = ttk.Button(
            buttons, text="下载并校验安装器", command=self._ask_installer_download)
        self.run_installer_button = ttk.Button(
            buttons, text="确认运行安装器", command=self._confirm_run_installer)
        ttk.Button(buttons, text="关闭", command=self.destroy).pack(side=tk.RIGHT, padx=6)

        self.content = ttk.Frame(main)
        self.content.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.heading = ttk.Label(
            self.content, text="正在检查更新", font=("Microsoft YaHei", 14, "bold"),
            wraplength=590, justify=tk.LEFT,
        )
        self.heading.pack(anchor=tk.W, fill=tk.X, pady=(0, 10))
        self.version_label = ttk.Label(
            self.content, text="", wraplength=590, justify=tk.LEFT)
        self.version_label.pack(anchor=tk.W, fill=tk.X, pady=(0, 8))
        self.message_label = ttk.Label(
            self.content, text="", wraplength=590, justify=tk.LEFT)
        self.message_label.pack(anchor=tk.W, fill=tk.X, pady=(0, 8))
        self.source_label = ttk.Label(
            self.content, text=f"更新来源：发布方 Fork {REPOSITORY}（不是上游仓库）",
            wraplength=590, justify=tk.LEFT, foreground="#555555")
        self.source_label.pack(anchor=tk.W, fill=tk.X, pady=(0, 8))
        self.error_label = ttk.Label(
            self.content, text="", wraplength=590, justify=tk.LEFT, foreground="#a00000")
        self.notes_heading = ttk.Label(
            self.content, text="更新说明", font=("Microsoft YaHei", 11, "bold"))
        self.notes_frame = ttk.Frame(self.content)
        self.notes_text = scrolledtext.ScrolledText(
            self.notes_frame, wrap=tk.WORD, font=("Microsoft YaHei", 10),
            height=12, undo=False,
        )
        # ScrolledText 自带唯一滚动条，避免高缩放下重复占位。
        self.notes_text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.show_checking()

    def _version_text(self):
        version = self.application.version_info()
        text = f"当前版本：{version['display_version']}"
        if version["development"]:
            text += f"\n开发构建 · 完整提交：{version['commit'] or '未知'}"
        return text

    def show_checking(self):
        if self.confirmation is not None and self.confirmation.winfo_exists():
            self.confirmation.destroy()
        self.confirmation = None
        self.result = None
        self.heading.configure(text="正在检查更新")
        self.version_label.configure(text=self._version_text())
        self.message_label.configure(text="正在主动查询发布方 Fork 的最新 Release，请稍候……")
        self.download_button.pack_forget()
        self.installer_button.pack_forget()
        self.run_installer_button.pack_forget()
        self.downloaded_installer = None
        self._installer_downloading = False
        self.error_label.pack_forget()
        self.notes_heading.pack_forget()
        self.notes_frame.pack_forget()

    def present(self, result):
        self.result = result
        headings = {
            "update_available": f"发现新版本：{result.get('latest_version', '')}",
            "no_update": "没有发现新版本",
            "network_error": "更新检查请求失败",
            "invalid_response": "更新检查收到非法响应",
            "check_failed": "更新检查失败",
        }
        self.heading.configure(text=headings.get(result["status"], "更新检查失败"))
        self.version_label.configure(text=self._version_text())
        self.message_label.configure(text=result["message"])
        self.download_button.pack_forget()
        self.installer_button.pack_forget()
        self.run_installer_button.pack_forget()
        self.downloaded_installer = None
        self.error_label.pack_forget()
        self.notes_heading.pack_forget()
        self.notes_frame.pack_forget()
        if result["status"] == "update_available":
            self.download_button.pack(side=tk.LEFT, padx=6)
            if result.get("installer_available"):
                self.installer_button.configure(state=tk.NORMAL)
                self.installer_button.pack(side=tk.LEFT, padx=6)
            self.notes_heading.pack(anchor=tk.W, fill=tk.X, pady=(4, 6))
            self.notes_frame.pack(fill=tk.BOTH, expand=True)
            self.notes_text.configure(state=tk.NORMAL)
            self.notes_text.delete("1.0", tk.END)
            self.notes_text.insert("1.0", result["release_notes"])
            self.notes_text.configure(state=tk.DISABLED)
        elif result.get("error"):
            self.error_label.configure(text=f"具体原因：{result['error']}")
            self.error_label.pack(anchor=tk.W, fill=tk.X, pady=(4, 8))

    def _ask_download_consent(self):
        if not self.result or self.result["status"] != "update_available":
            return
        release_url = self.result["release_url"]
        self.confirmation = UpdateDownloadConfirmation(
            self, release_url,
            lambda: self._open_download_after_consent(release_url))
        self.confirmation.grab_set()

    def _open_download_after_consent(self, release_url):
        try:
            opened = self.application.open_update_download(
                consent=True, release_url=release_url)
        except Exception as error:
            opened = False
            detail = str(error)
        else:
            detail = "确认可能已失效，或浏览器未接受请求；请重新检查更新后再试"
        if opened:
            self.message_label.configure(
                text="已请求系统浏览器打开 Release 下载入口；未自动下载或安装。")
        else:
            self.error_label.configure(text=f"无法打开下载页面：{detail}")
            self.error_label.pack(anchor=tk.W, fill=tk.X, pady=(4, 8))
    def _ask_installer_download(self):
        if (not self.result or self.result["status"] != "update_available"
                or self._installer_downloading):
            return
        asset = self.result.get("installer") or {}
        confirmed = messagebox.askyesno(
            "确认下载安装器",
            "是否从发布方 Fork 下载这个新版本安装器？\n\n"
            f"版本：{self.result['latest_version']}\n文件：{asset.get('name', '')}\n"
            "下载后必须核验 Release 提供的 SHA-256；本步骤不会运行安装器。",
            parent=self,
        )
        if not confirmed:
            return
        destination = filedialog.askdirectory(
            title="选择安装器下载目录（不会覆盖同名异哈希文件）", parent=self)
        if not destination:
            return
        self._installer_downloading = True
        self.installer_button.configure(state=tk.DISABLED)
        self.message_label.configure(text="正在下载并核验安装器；不会自动安装……")
        release_url = self.result["release_url"]

        def worker():
            try:
                result = self.application.download_update_installer(
                    destination, consent=True, release_url=release_url)
            except Exception as error:
                result = {
                    "status": "download_failed",
                    "message": "安装器下载或 SHA-256 校验失败，未运行安装器。",
                    "error": str(error),
                }
            try:
                self.after(0, lambda: self._present_installer_download(result))
            except tk.TclError:
                pass

        threading.Thread(target=worker, daemon=True, name="confirmed-installer-download").start()

    def _present_installer_download(self, result):
        self._installer_downloading = False
        self.installer_button.configure(state=tk.NORMAL)
        self.message_label.configure(text=result["message"])
        if result["status"] == "installer_ready":
            self.downloaded_installer = result
            self.run_installer_button.pack(side=tk.LEFT, padx=6)
        elif result.get("error"):
            self.error_label.configure(text=f"具体原因：{result['error']}")
            self.error_label.pack(anchor=tk.W, fill=tk.X, pady=(4, 8))

    def _confirm_run_installer(self):
        downloaded = self.downloaded_installer
        if not downloaded:
            return
        confirmed = messagebox.askyesno(
            "单独确认运行安装器",
            "安装器已下载并通过 SHA-256 校验。是否现在退出当前应用并以交互方式运行安装器？\n\n"
            f"版本：{downloaded['latest_version']}\nSHA-256：{downloaded['sha256']}\n\n"
            "升级器会先备份并验证普通配置和数据库；卸载默认保留数据。",
            parent=self,
        )
        if not confirmed:
            return
        try:
            launched = self.application.run_update_installer(
                downloaded["installer_file"], consent=True,
                release_url=downloaded["release_url"])
        except Exception as error:
            launched = False
            detail = str(error)
        else:
            detail = "文件已变化、确认已失效或系统拒绝启动；请重新下载并校验"
        if not launched:
            self.error_label.configure(text=f"安装器未运行：{detail}")
            self.error_label.pack(anchor=tk.W, fill=tk.X, pady=(4, 8))
            return
        callback = self.on_installer_launched
        self.destroy()
        if callback is not None:
            callback()


class CloseDialog(tk.Toplevel):
    """监控中关闭的三选一对话框；选择只在用户点击按钮后返回。"""

    def __init__(self, parent):
        super().__init__(parent)
        self.title("关闭窗口")
        self.resizable(True, True)
        self.transient(parent)
        self.result = None
        self.remember_var = tk.BooleanVar(value=False)

        width = 520
        available_height = max(420, parent.winfo_screenheight() - 80)
        self.minsize(width, min(500, available_height))
        self.geometry(f"{width}x{min(500, available_height)}")
        body = ttk.Frame(self, padding=20)
        body.pack(fill=tk.BOTH, expand=True)

        # 先保留底部操作区，避免高缩放下最后排入的“取消”被压成一条线。
        actions = ttk.Frame(body)
        actions.pack(side=tk.BOTTOM, fill=tk.X)
        ttk.Button(
            actions, text="后台到托盘", command=lambda: self._choose("tray"),
        ).pack(fill=tk.X, pady=4)
        ttk.Button(
            actions, text="停止并退出", command=lambda: self._choose("exit"),
        ).pack(fill=tk.X, pady=4)
        ttk.Button(actions, text="取消", command=self._cancel).pack(fill=tk.X, pady=4)

        content = ttk.Frame(body)
        content.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        ttk.Label(
            content,
            text="监控正在运行。请选择转到系统托盘继续监控，或停止监控并退出。",
            wraplength=460,
            justify=tk.LEFT,
        ).pack(fill=tk.X, pady=(0, 12))
        ttk.Label(
            content,
            text="托盘不可用时会明确提示，窗口不会隐藏；取消则继续显示本窗口。",
            wraplength=460,
            justify=tk.LEFT,
        ).pack(fill=tk.X, pady=(0, 12))
        ttk.Checkbutton(
            content, text="记住本次关闭选择", variable=self.remember_var,
        ).pack(anchor=tk.W, pady=(0, 12))

        # 以真实字体/换行后的请求高度为准，同时保留屏幕边界。
        self.update_idletasks()
        height = min(available_height, max(500, self.winfo_reqheight()))
        self.geometry(f"{width}x{height}")
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.grab_set()
        self.focus_set()

    def _choose(self, action):
        self.result = {"action": action, "remember": self.remember_var.get()}
        self.destroy()

    def _cancel(self):
        self.result = None
        self.destroy()

    def show(self):
        self.wait_window()
        return self.result


class MonitorGUI:
    """招投标监控系统GUI - V3 多邮箱支持"""
    
    DEFAULT_KEYWORDS = "光伏,风电,风电场,风力发电,风叶,光伏巡检,风电巡检,无人机巡检,光伏无人机,风机巡检,风力发电巡检,光伏电站无人机,风电场无人机,光伏运维,风机运维,叶片巡检,红外巡检,新能源巡检"
    DEFAULT_EXCLUDE = "测绘无人机,航拍无人机,植保无人机,农业无人机,消防无人机,安防无人机,物流无人机,培训,清洗服务,清洁服务,监理,咨询服务,设计服务,工程施工,安装工程"
    DEFAULT_MUST_CONTAIN = "无人机"
    DEFAULT_INTERVAL = 20
    
    def __init__(self, application=None, tray_adapter=None):
        self.application = application or DesktopApplication()
        self.CONFIG_FILE = self.application.config_file
        self.LOG_FILE = self.application.log_file
        self.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.root = tk.Tk()
        self.root.title(self.application.version_info()["window_title"])
        self.root.geometry("720x920")
        self.root.resizable(True, True)
        
        # 设置主题样式 - 使用系统默认主题获得正确的复选框样式
        style = ttk.Style()
        try:
            # 使用 'winnative' 或 'vista' 主题以获得正确的复选框勾选显示
            if 'vista' in style.theme_names():
                style.theme_use('vista')
            elif 'winnative' in style.theme_names():
                style.theme_use('winnative')
            else:
                style.theme_use('clam')
        except:
            pass
        
        # 创建菜单栏
        self._create_menu_bar()
        
        # 默认主题配置 - 清爽白色主题
        self.theme_config = {
            'mode': 'color',
            'bg': '#f5f5f5',      # 浅灰色背景
            'card': '#ffffff',    # 白色卡片
            'accent': '#1976d2',  # 蓝色强调色
            'image_path': '',
            'opacity': 0.9
        }
        
        # 主题与业务配置均从桌面 Module 读取。
        if self.CONFIG_FILE.exists():
            try:
                cfg = self.application.load_config()
                if 'theme' in cfg:
                    self.theme_config.update(cfg['theme'])
            except Exception:
                pass
        
        # 颜色方案 - 白色主题
        BG_DARK = self.theme_config['bg']
        BG_CARD = self.theme_config['card']
        BG_LIGHT = '#e8e8e8'
        ACCENT = self.theme_config['accent']
        ACCENT_HOVER = '#1565c0'
        TEXT_PRIMARY = "#333333"
        TEXT_SECONDARY = "#666666"
        SUCCESS = "#4ade80"
        WARNING = "#fbbf24"
        DANGER = "#f87171"
        
        # 保存颜色供后续使用
        self.colors = {
            'bg': BG_DARK, 'card': BG_CARD, 'light': BG_LIGHT,
            'accent': ACCENT, 'text': TEXT_PRIMARY, 'text2': TEXT_SECONDARY,
            'success': SUCCESS, 'warning': WARNING, 'danger': DANGER
        }
        
        self.bg_image = None
        self.bg_photo = None
        
        # 自定义样式
        style.configure("TFrame", background=BG_DARK)
        style.configure("Card.TFrame", background=BG_CARD)
        
        style.configure("TLabel", background=BG_DARK, foreground=TEXT_PRIMARY, font=("Microsoft YaHei", 10))
        style.configure("Secondary.TLabel", background=BG_DARK, foreground=TEXT_SECONDARY, font=("Microsoft YaHei", 9))
        style.configure("Header.TLabel", font=("Microsoft YaHei", 20, "bold"), foreground=ACCENT, background=BG_DARK)
        style.configure("SubHeader.TLabel", font=("Microsoft YaHei", 11, "bold"), foreground=TEXT_PRIMARY, background=BG_CARD)
        
        style.configure("TLabelframe", background=BG_CARD, bordercolor=BG_LIGHT)
        style.configure("TLabelframe.Label", font=("Microsoft YaHei", 10, "bold"), background=BG_CARD, foreground=ACCENT)
        
        # 按钮样式
        style.configure("TButton", font=("Microsoft YaHei", 10), padding=8, background=BG_LIGHT, foreground=TEXT_PRIMARY)
        style.map("TButton", background=[('active', ACCENT), ('pressed', ACCENT)])
        
        style.configure("Action.TButton", font=("Microsoft YaHei", 11, "bold"), padding=10)
        style.map("Action.TButton", background=[('active', ACCENT_HOVER)])
        
        style.configure("Start.TButton", font=("Microsoft YaHei", 11, "bold"), foreground=SUCCESS)
        style.configure("Stop.TButton", font=("Microsoft YaHei", 11, "bold"), foreground=DANGER)
        
        # 输入框
        style.configure("TEntry", fieldbackground=BG_LIGHT, foreground=TEXT_PRIMARY, insertcolor=TEXT_PRIMARY)
        
        # 复选框 - 使用绿色勾选指示
        style.configure("TCheckbutton", 
                       background=BG_CARD, 
                       foreground=TEXT_PRIMARY, 
                       font=("Microsoft YaHei", 10),
                       indicatorcolor=BG_LIGHT,
                       indicatorrelief='flat')
        style.map("TCheckbutton", 
                 background=[('active', BG_CARD)],
                 indicatorcolor=[('selected', SUCCESS), ('!selected', BG_LIGHT)])
        
        # 分隔线
        style.configure("TSeparator", background=BG_LIGHT)
        
        self.root.configure(bg=BG_DARK)
        
        # 状态变量
        self._stop_requested = False
        self._closing = False
        self._background = False
        
        # 日志与 UI 回调队列 (用于线程安全的显示)
        self.log_queue = queue.Queue()
        self.ui_queue = queue.Queue()
        
        # 邮箱列表 (默认空，需用户配置)
        self.email_configs: List[Dict] = []
        
        # 短信配置 (默认空，需用户配置阿里云AccessKey)
        self.sms_config = {
            'provider': 'aliyun',
            'sign_name': '',
            'template_code': '',
            'access_key_id': '',
            'access_key_secret': '',
            'phone_list': []
        }
        
        # 微信配置 (默认空，需用户配置PushPlus Token)
        self.wechat_config = {
            'provider': 'pushplus',
            'token': ''
        }
        
        # 语音电话配置 (默认空，需用户配置)
        self.voice_config = {
            'provider': 'aliyun',
            'access_key_id': '',
            'access_key_secret': '',
            'called_show_number': '',
            'tts_code': '',
            'phone_list': []
        }
        
        # 系统配置
        # 自启动以 Windows 当前用户的专用值为准；配置只保留兼容快照。
        self.auto_start_enabled = False
        
        # 网站配置 - 默认启用所有内置网站
        self.enabled_sites = [
            'chinabidding', 'dlzb', 'chinabiddingcc', 'gdtzb', 'cpeinet', 'espic',
            'chng', 'powerchina', 'powerchina_bid', 'powerchina_ec', 'powerchina_scm',
            'powerchina_idx', 'powerchina_nw', 'ceec', 'chdtp', 'chec_gys', 'chinazbcg',
            'cdt', 'ebidding', 'neep', 'ceic', 'sgcc', 'cecep', 'gdg', 'crpower', 'crc',
            'longi', 'cgnpc', 'dongfang', 'zjycgzx', 'ctg', 'sdicc', 'csg', 'sgccetp',
            'powerbeijing', 'ccccltd', 'jchc', 'minmetals', 'sunwoda', 'cnbm', 'hghn',
            'xcmg', 'xinecai', 'ariba', 'faw'
        ]
        self.custom_sites = []
        
        # 联系人列表 (默认空，需用户配置)
        self.contacts: List[Dict] = []

        
        # 新安装全局通知默认全部关闭；已保存的显式值由 _load_config 保留。
        self.notify_email = False
        self.notify_sms = False
        self.notify_wechat = False
        self.notify_voice = False

        # 托盘回调切回 Tk 主线程；业务关闭/停止仍由桌面 Module 决策。
        self.tray = tray_adapter or SystemTray(app_name="招标监控")
        self.tray.set_callbacks(
            on_show=lambda: self._post_to_ui(self._show_window),
            on_quit=lambda: self._post_to_ui(self._quit_app),
        )
        
        # 初始化日志文件
        self._init_log_file()
        
        # 创建界面
        self._create_widgets()
        
        # 设置日志系统
        self._setup_logging()
        
        # 加载配置
        self._load_config()
        self._refresh_notification_channel_status()
        self._offer_credential_migration()
        self._offer_notification_ledger_migration()
        self._offer_ai_review_migration()
        self._sync_autostart_from_system()
        self._update_close_preference()
        self._refresh_source_status()
        
        # 设置窗口关闭事件
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        
        # 启动时输出欢迎信息
        self.log("🚀 招投标监控系统启动成功")
        diagnostics = self.application.data_diagnostics()
        self.log(f"📁 数据目录：{diagnostics['data_home']}")
        if diagnostics['legacy_home']:
            self.log(f"旧版数据目录：{diagnostics['legacy_home']}")
        if diagnostics['migration_required']:
            self.log(diagnostics['message'])
        self.log(f"📧 邮箱: {len(self.email_configs)} 个已配置")
        self.log(f"📱 短信: {len(self.sms_config.get('phone_list', []))} 个号码")
        self.log(f"💬 微信: {'已配置' if self.wechat_config.get('token') else '未配置'}")
        
        # 强制更新 Selenium 状态（确保启动时检查）
        self._update_selenium_status()
        
        # 启动日志队列处理器
        self._process_log_queue()
    
    def _offer_credential_migration(self, show_status=False):
        """Legacy plaintext is migrated only after an explicit GUI consent."""
        try:
            pending = self.application.migrate_legacy_credentials()
        except Exception as error:
            safe = self.application.redact_sensitive(str(error))
            self.log(f"旧凭据状态检查失败：{safe}")
            return
        if pending["status"] != "consent_required":
            if show_status:
                messagebox.showinfo("秘密凭据迁移", "当前没有需要迁移的旧明文凭据。", parent=self.root)
            return
        consent = messagebox.askyesno(
            "旧版秘密凭据迁移",
            "检测到旧版普通配置中的 AI Key、邮箱授权码或通知密钥。\n\n"
            "同意后，程序会先创建不含秘密的普通配置备份，再把秘密迁入当前 Windows 用户的凭据管理器，"
            "验证读取后清理旧明文。迁移失败会恢复旧配置并明确提示。\n\n"
            "是否同意现在迁移？",
            parent=self.root,
        )
        if not consent:
            self.log("旧版明文凭据尚未迁移；为避免未经同意改写，保存配置已暂停")
            messagebox.showwarning(
                "尚未迁移", "你尚未同意迁移。旧配置保持原样；保存新配置前需要完成迁移。",
                parent=self.root)
            return
        try:
            result = self.application.migrate_legacy_credentials(consent=True)
        except Exception as error:
            safe = self.application.redact_sensitive(str(error))
            self.log(f"凭据迁移失败：{safe}")
            messagebox.showerror("凭据迁移失败", safe, parent=self.root)
            return
        self.log(f"旧版秘密迁移完成；无秘密普通配置备份：{result['backup_file']}")
        messagebox.showinfo(
            "迁移完成", "秘密已迁入当前用户凭据存储，读取与旧配置清理均已验证。",
            parent=self.root)

    def _offer_notification_ledger_migration(self, show_status=False):
        """Offer explicit, backed-up migration without blocking new installations."""
        try:
            pending = self.application.migrate_notification_ledger()
        except Exception as error:
            safe = self.application.redact_sensitive(str(error))
            self.log(f"旧通知账本状态检查失败：{safe}")
            return
        if pending["status"] != "confirmation_required":
            if show_status:
                messagebox.showinfo("通知账本迁移", "当前通知账本无需迁移。", parent=self.root)
            return
        consent = messagebox.askyesno(
            "旧通知账本迁移",
            "检测到旧版布尔通知记录。迁移会先创建并验证 SQLite 备份；"
            "历史成功最多成为已提交，不会推定为已送达。\n\n"
            "迁移失败会恢复原数据库并保留备份。是否现在迁移？",
            parent=self.root,
        )
        if not consent:
            self.log("旧通知账本尚未迁移；原数据库保持不变，可在数据管理中稍后迁移")
            return
        try:
            result = self.application.migrate_notification_ledger(confirmed=True)
        except Exception as error:
            safe = self.application.redact_sensitive(str(error))
            self.log(f"通知账本迁移失败：{safe}")
            messagebox.showerror("通知账本迁移失败", safe, parent=self.root)
            return
        self.log(f"通知账本迁移完成；历史成功仅记为已提交。备份：{result['backup_file']}")
        messagebox.showinfo("通知账本迁移完成", result["message"], parent=self.root)

    def _offer_ai_review_migration(self, show_status=False):
        """Preserve legacy pending AI records only after explicit backed-up consent."""
        try:
            pending = self.application.migrate_ai_review_states()
        except Exception as error:
            safe = self.application.redact_sensitive(str(error))
            self.log(f"旧 AI 待复核状态检查失败：{safe}")
            return
        if pending["status"] != "confirmation_required":
            if show_status:
                messagebox.showinfo(
                    "AI 三态记录迁移", "当前公告与待复核记录无需迁移。", parent=self.root)
            return
        if not show_status and not pending.get("legacy_pending_count"):
            # 普通旧公告仍按原样展示；只有确有旁表待复核时才增加启动确认。
            return
        consent = messagebox.askyesno(
            "旧 AI 待复核记录迁移",
            "检测到旧版公告模型或待复核旁表。迁移会先创建并验证 SQLite 备份，"
            "保留已有待复核公告及原因，不调用 AI、不发送通知、不重复生成公告。\n\n"
            "过去已被丢弃、从未入库的 AI 筛除公告无法恢复，本次迁移不会伪称找回。"
            "是否现在迁移？",
            parent=self.root,
        )
        if not consent:
            self.log("旧 AI 待复核记录尚未迁移；原数据库保持不变，可在数据管理中稍后迁移")
            return
        try:
            result = self.application.migrate_ai_review_states(confirmed=True)
        except Exception as error:
            safe = self.application.redact_sensitive(str(error))
            self.log(f"AI 三态记录迁移失败：{safe}")
            messagebox.showerror("AI 三态记录迁移失败", safe, parent=self.root)
            return
        self.log(f"AI 三态记录迁移完成；未重复通知。备份：{result['backup_file']}")
        messagebox.showinfo("AI 三态记录迁移完成", result["message"], parent=self.root)

    def _init_log_file(self):
        try:
            with open(self.LOG_FILE, 'a', encoding='utf-8') as f:
                f.write("\n" + "=" * 60 + "\n")
                f.write(f"=== 新会话启动: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} ===\n")
                f.write("=" * 60 + "\n")
        except:
            pass
    
    def _setup_logging(self):
        """设置日志系统，将所有日志输出到GUI和文件"""
        import logging
        
        class GUILogHandler(logging.Handler):
            def __init__(self, gui_instance):
                super().__init__()
                self.gui = gui_instance
            
            def emit(self, record):
                try:
                    msg = self.format(record)
                    # 退出后不再触碰 Tk；其余时候由统一入口切回主线程。
                    self.gui._post_to_ui(self.gui.log, msg)
                except:
                    pass
        
        # 配置根日志
        root_logger = logging.getLogger()
        root_logger.setLevel(logging.INFO)
        
        # 清除现有 handlers
        root_logger.handlers.clear()
        
        # 添加 GUI handler
        gui_handler = GUILogHandler(self)
        gui_handler.setFormatter(logging.Formatter('%(name)s: %(message)s'))
        gui_handler.addFilter(SecretRedactionFilter(self.application.redact_sensitive))
        root_logger.addHandler(gui_handler)
        
        # 添加文件 handler
        try:
            file_handler = logging.FileHandler(self.LOG_FILE, encoding='utf-8')
            file_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(name)s: %(message)s'))
            file_handler.addFilter(SecretRedactionFilter(self.application.redact_sensitive))
            root_logger.addHandler(file_handler)
        except:
            pass

    def _configure_theme(self):
        """打开主题配置对话框"""
        dialog = ThemeConfigDialog(self.root, self.theme_config)
        previous = copy.deepcopy(self.theme_config)
        self.root.wait_window(dialog)
        
        if dialog.result:
            self.theme_config.update(dialog.result)
            self._apply_theme()
            if not self._save_config():
                self.theme_config = previous
                self._apply_theme()
                return
            
    def _apply_theme(self):
        """应用当前主题配置"""
        # 更新颜色
        self.colors['bg'] = self.theme_config['bg']
        self.colors['card'] = self.theme_config['card']
        self.colors['light'] = self.theme_config['card']
        self.colors['accent'] = self.theme_config['accent']
        
        # 更新样式
        style = ttk.Style()
        
        # 透明样式配置
        if self.theme_config.get('mode') == 'image':
            style.layout('Transparent.TFrame', [('Frame.border', {'sticky': 'nswe'})])
        else:
            style.layout('Transparent.TFrame', [('Frame.border', {'sticky': 'nswe'}), ('Frame.fill', {'sticky': 'nswe'})])
            
        style.configure("Transparent.TFrame", background=self.colors['bg'])
        style.configure("TFrame", background=self.colors['bg'])
        style.configure("Card.TFrame", background=self.colors['card'])
        style.configure("TLabel", background=self.colors['bg'], foreground=self.colors['text'])
        style.configure("Header.TLabel", foreground=self.colors['accent'], background=self.colors['bg'])
        style.configure("SubHeader.TLabel", background=self.colors['card'])
        style.configure("TLabelframe", background=self.colors['card'], bordercolor=self.colors['light'])
        style.configure("TLabelframe.Label", background=self.colors['card'], foreground=self.colors['accent'])
        style.configure("TButton", background=self.colors['light'], foreground=self.colors['text'])
        style.map("TButton", background=[('active', self.colors['accent'])])
        style.configure("TCheckbutton", background=self.colors['card'], foreground=self.colors['text'])
        style.map("TCheckbutton", background=[('active', self.colors['card'])])
        
        self.root.configure(bg=self.colors['bg'])
        
        # 处理背景图片
        if self.theme_config['mode'] == 'image' and self.theme_config['image_path'] and PIL_AVAILABLE:
            try:
                image_path = self.application.home / self.theme_config['image_path']
                if os.path.exists(image_path):
                    # 加载图片
                    pil_image = Image.open(image_path)
                    
                    # 调整大小以适应窗口
                    w, h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
                    pil_image = pil_image.resize((w, h), Image.Resampling.LANCZOS)
                    
                    # 应用透明度 (通过与黑色背景混合)
                    opacity = self.theme_config.get('opacity', 0.9)
                    if opacity < 1.0:
                        # 创建黑色背景
                        bg = Image.new('RGB', pil_image.size, (0, 0, 0))
                        pil_image = Image.blend(bg, pil_image, opacity)
                    
                    self.bg_photo = ImageTk.PhotoImage(pil_image)
                    self.bg_image = pil_image # keep ref
                    
                    # 尝试设置 Canvas 背景
                    for widget in self.root.winfo_children():
                        if isinstance(widget, tk.Canvas):
                            # 删除旧背景
                            widget.delete("bg_img")
                            # 创建新背景
                            widget.create_image(0, 0, image=self.bg_photo, anchor="nw", tags="bg_img")
                            widget.lower("bg_img")
                            break
            except Exception as e:
                print(f"Failed to load background image: {e}")
        else:
            # 清除背景图
            self.bg_photo = None
            for widget in self.root.winfo_children():
                if isinstance(widget, tk.Canvas):
                    widget.delete("bg_img")
                    widget.configure(bg=self.colors['bg'])
                    
        # 更新 Footer
        if hasattr(self, 'footer_frame'):
            self.footer_frame.config(bg=self.colors['bg'])
            self.status_label.config(bg=self.colors['bg'])
            self.clock_label.config(bg=self.colors['bg'])
            self.footer_sep.config(bg=self.colors['light'])
            self.author_label.config(bg=self.colors['bg'])

    def _create_widgets(self):
        # 创建Canvas和滚动条实现滚动
        canvas = tk.Canvas(self.root, bg=self.colors['bg'], highlightthickness=0)
        scrollbar = ttk.Scrollbar(self.root, orient="vertical", command=canvas.yview)
        
        # main_frame 放在 canvas 内
        main_frame = ttk.Frame(canvas, padding="20", style="Transparent.TFrame")
        
        # 配置滚动
        main_frame.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=main_frame, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        
        # 鼠标滚轮绑定
        def _on_mousewheel(event):
            canvas.yview_scroll(int(-1*(event.delta/120)), "units")
        canvas.bind_all("<MouseWheel>", _on_mousewheel)
        
        # 布局
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        # 动态调整 canvas 内 frame 宽度
        def _on_canvas_configure(event):
            canvas.itemconfig(canvas.find_withtag("all")[0], width=event.width - 10)
        canvas.bind("<Configure>", _on_canvas_configure)
        
        # ========== 头部横幅 (渐变效果) ==========
        header_canvas = tk.Canvas(main_frame, height=120, highlightthickness=0)
        header_canvas.pack(fill=tk.X, pady=(0, 15))
        
        def draw_header_gradient(event=None):
            w = event.width if event else 700
            header_canvas.delete("gradient")
            # 渐变从深蓝到紫色
            colors = [
                "#1e3a5f", "#1e4a6f", "#2a5a7f", "#3a6a8f", 
                "#4a7a9f", "#5a8aaf", "#4a6fbf", "#3a5fcf"
            ]
            step = w // len(colors)
            for i, color in enumerate(colors):
                header_canvas.create_rectangle(
                    i * step, 0, (i + 1) * step + 5, 120,
                    fill=color, outline="", tags="gradient"
                )
            # 装饰性元素 - 简洁的线条装饰
            header_canvas.create_line(20, 95, w - 20, 95, 
                                      fill="#5a9adf", width=1, tags="gradient")
            # 右侧小装饰
            header_canvas.create_rectangle(w - 80, 15, w - 20, 25, 
                                          fill="#5a9adf", outline="", tags="gradient")
        
        header_canvas.bind("<Configure>", draw_header_gradient)
        self.root.after(100, draw_header_gradient)
        
        # 头部文字 - 使用透明背景
        title_frame = tk.Frame(header_canvas)
        title_frame.place(relx=0.5, rely=0.5, anchor="center")
        
        # 主标题 - 透明背景
        title_label = tk.Label(title_frame, text="📊 招标监控系统", 
                               font=("Microsoft YaHei", 22, "bold"), 
                               fg="white")
        title_label.pack()
        # 设置透明背景
        title_label.configure(bg=header_canvas.cget('bg'))
        title_frame.configure(bg=header_canvas.cget('bg'))
        
        # 副标题 - 透明背景
        subtitle_label = tk.Label(title_frame, text="✨ 实时监控 · 智能筛选 · 多渠道通知 ✨", 
                                  font=("Microsoft YaHei", 11), 
                                  fg="#b8d4ff")
        subtitle_label.pack(pady=(5, 0))
        subtitle_label.configure(bg=header_canvas.cget('bg'))
        
        # 延迟更新背景色（等待渐变绘制后）
        def update_label_bg():
            try:
                # 使用渐变中间的颜色
                title_label.configure(bg="#3a6a8f")
                title_frame.configure(bg="#3a6a8f")
                subtitle_label.configure(bg="#3a6a8f")
            except:
                pass
        self.root.after(150, update_label_bg)
        
        # === 搜索配置 ===
        search_frame = ttk.LabelFrame(main_frame, text="🔍 搜索配置", padding="15")
        search_frame.pack(fill=tk.X, pady=10)
        
        # 关键字
        ttk.Label(search_frame, text="关注关键词 (逗号分隔):").grid(row=0, column=0, sticky=tk.W, pady=5)
        self.keywords_var = tk.StringVar(value=self.DEFAULT_KEYWORDS)
        ttk.Entry(search_frame, textvariable=self.keywords_var, font=("Microsoft YaHei", 10), width=40).grid(row=0, column=1, sticky=tk.EW, padx=10, pady=5)
        
        # 排除词
        ttk.Label(search_frame, text="排除关键词 (逗号分隔):").grid(row=1, column=0, sticky=tk.W, pady=5)
        self.exclude_var = tk.StringVar(value=self.DEFAULT_EXCLUDE)
        ttk.Entry(search_frame, textvariable=self.exclude_var, font=("Microsoft YaHei", 10), width=40).grid(row=1, column=1, sticky=tk.EW, padx=10, pady=5)
        
        # 必须包含（产品词 - AND组）
        ttk.Label(search_frame, text="必须包含 (产品词):").grid(row=2, column=0, sticky=tk.W, pady=5)
        self.must_contain_var = tk.StringVar(value=self.DEFAULT_MUST_CONTAIN)
        ttk.Entry(search_frame, textvariable=self.must_contain_var, font=("Microsoft YaHei", 10), width=40).grid(row=2, column=1, sticky=tk.EW, padx=10, pady=5)
        
        # 提示说明
        hint_label = ttk.Label(search_frame, text="💡 提示：结果必须同时包含\"关注词\"中的任一个 + \"必须包含\"中的任一个", 
                              font=("Microsoft YaHei", 9), foreground="#888")
        hint_label.grid(row=3, column=0, columnspan=2, sticky=tk.W, pady=(5, 0))
        
        search_frame.columnconfigure(1, weight=1)
        
        # === 网站源管理 ===
        site_frame = ttk.LabelFrame(main_frame, text="🌐 网站源配置", padding="15")
        site_frame.pack(fill=tk.X, pady=10)
        
        ttk.Button(site_frame, text="⚙️ 管理监控网站 (内置/自定义)", command=self._manage_sites, style="Action.TButton").pack(fill=tk.X)
        self.source_summary_var = tk.StringVar(value="正在读取来源状态...")
        self.source_detail_var = tk.StringVar(value="")
        tk.Label(
            site_frame, textvariable=self.source_summary_var, anchor=tk.W,
            justify=tk.LEFT, wraplength=560, bg=self.colors['card'], fg=self.colors['text2'],
            font=("Microsoft YaHei", 9),
        ).pack(fill=tk.X, pady=(8, 2))
        tk.Label(
            site_frame, textvariable=self.source_detail_var, anchor=tk.W,
            justify=tk.LEFT, wraplength=560, bg=self.colors['card'], fg=self.colors['text2'],
            font=("Microsoft YaHei", 9),
        ).pack(fill=tk.X, pady=(0, 4))
        
        # Selenium模式开关
        selenium_frame = ttk.Frame(site_frame)
        selenium_frame.pack(fill=tk.X, pady=(10, 0))
        
        # 检测 Selenium 是否可用
        check_result = self._check_selenium_available()
        # 初始状态下，如果只是没安装Driver，也视为 False，需要点击按钮去修复
        # 但这里我们只记录状态，具体能不能勾选由 toggle 函数控制
        self.selenium_available = check_result['status']
        
        # 默认值: 如果环境OK且配置为Enabled，则True；否则False
        saved_selenium = True # 默认值，会被load_config覆盖
        self.use_selenium_var = tk.BooleanVar(value=True)  # 默认启用
        
        def on_selenium_toggle():
            # 只有在 checkbox 被点击时触发
            current_val = self.use_selenium_var.get()
            
            # 如果是试图启用 (从 False -> True)
            if current_val:
                # 检查环境
                check = self._check_selenium_available()
                if not check['status']:
                    # 环境不通，禁止勾选
                    self.use_selenium_var.set(False)
                    messagebox.showwarning(
                        "环境未就绪", 
                        "⚠️ 无法启用浏览器模式\n\n"
                        "检测到当前环境尚未准备就绪。\n"
                        "请点击右侧的【🛠️ 检测/安装环境】按钮，\n"
                        "让程序自动为您配置好环境后，再来开启此选项。"
                    )
                    return

            desired = self.use_selenium_var.get()
            if not self._save_config():
                self.use_selenium_var.set(not desired)
                self._update_selenium_status()
                return
            status = "启用" if desired else "禁用"
            self.log(f"✅ Selenium浏览器模式已{status}")
            self._update_selenium_status()
        
        self.selenium_cb = ttk.Checkbutton(
            selenium_frame, 
            text="🌐 浏览器模式 (Selenium) · 支持动态页面",
            variable=self.use_selenium_var,
            command=on_selenium_toggle
        )
        self.selenium_cb.pack(side=tk.LEFT)
        ToolTip(self.selenium_cb, "支持动态页面；验证码、登录限制和网站故障仍需人工处理，不保证所有网站均可采集。")
        
        # 统一的环境检测/状态按钮
        # 初始状态根据检查结果设置，在 _update_selenium_status 中会再次刷新
        self.selenium_env_btn = tk.Button(
            selenium_frame,
            text="🛠️ 检测/安装环境",
            command=self._diagnose_selenium_env,
            font=("Microsoft YaHei", 9),
            relief=tk.GROOVE,
            padx=10
        )
        self.selenium_env_btn.pack(side=tk.LEFT, padx=15)

        # 更新状态显示
        self._update_selenium_status()
        
        # === 通知配置 ===
        notify_frame = ttk.LabelFrame(main_frame, text="📨 通知配置", padding="15")
        notify_frame.pack(fill=tk.X, pady=10)
        
        # 联系人列表
        ttk.Label(notify_frame, text="👥 通知联系人:", font=('微软雅黑', 10, 'bold')).pack(anchor=tk.W)
        
        contact_list_frame = ttk.Frame(notify_frame)
        contact_list_frame.pack(fill=tk.X, pady=5)
        
        # 联系人列表容器（带滚动）
        self.contact_canvas = tk.Canvas(contact_list_frame, height=100, bg=self.colors['light'], highlightthickness=0)
        self.contact_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        
        self.contact_inner_frame = ttk.Frame(self.contact_canvas)
        self.contact_canvas.create_window((0, 0), window=self.contact_inner_frame, anchor="nw")
        
        # 保存联系人勾选状态的变量列表
        self.contact_vars = []
        
        # 隐藏的 Listbox 用于保持编辑/删除选中功能
        self.contact_listbox = tk.Listbox(contact_list_frame, height=0, width=0)
        
        # 联系人按钮
        contact_btn_frame = ttk.Frame(contact_list_frame)
        contact_btn_frame.pack(side=tk.LEFT, padx=5)
        ttk.Button(contact_btn_frame, text="➕ 添加", command=self._add_contact, width=8).pack(pady=2)
        ttk.Button(contact_btn_frame, text="✏️ 编辑", command=self._edit_contact, width=8).pack(pady=2)
        ttk.Button(contact_btn_frame, text="🗑️ 删除", command=self._delete_contact, width=8).pack(pady=2)
        
        # 联系人详情显示
        self.contact_detail = ttk.Label(notify_frame, text="", foreground="#666", font=('微软雅黑', 8))
        self.contact_detail.pack(fill=tk.X, pady=5)
        
        ttk.Separator(notify_frame, orient='horizontal').pack(fill=tk.X, pady=8)
        
        # 通知方式开关
        ttk.Label(notify_frame, text="📢 通知方式 (全局开关):", font=('微软雅黑', 9)).pack(anchor=tk.W)
        method_frame = ttk.Frame(notify_frame)
        method_frame.pack(fill=tk.X, pady=5)
        
        self.email_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(method_frame, text="📧 邮箱", variable=self.email_enabled).pack(side=tk.LEFT, padx=10)
        
        self.sms_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(method_frame, text="📱 短信", variable=self.sms_enabled).pack(side=tk.LEFT, padx=10)
        
        self.wechat_enabled = tk.BooleanVar(value=False)
        ttk.Checkbutton(method_frame, text="💬 微信", variable=self.wechat_enabled).pack(side=tk.LEFT, padx=10)
        
        self.voice_enabled = tk.BooleanVar(value=False)  # 新安装默认关闭
        ttk.Checkbutton(method_frame, text="📞 语音", variable=self.voice_enabled).pack(side=tk.LEFT, padx=10)
        
        # 短信/语音API配置按钮
        api_frame = ttk.Frame(notify_frame)
        api_frame.pack(fill=tk.X, pady=5)
        ttk.Button(api_frame, text="⚙️ 短信API配置", command=self._configure_sms).pack(side=tk.LEFT, padx=5)
        ttk.Button(api_frame, text="⚙️ 语音API配置", command=self._configure_voice).pack(side=tk.LEFT, padx=5)
        self.notification_channel_status_var = tk.StringVar(value="正在读取渠道验证状态…")
        ttk.Label(
            notify_frame, textvariable=self.notification_channel_status_var,
            wraplength=650, foreground="#666", justify=tk.LEFT,
        ).pack(anchor=tk.W, fill=tk.X, pady=(4, 2))
        
        # === 系统设置 ===
        sys_frame = ttk.LabelFrame(main_frame, text="⚙️ 系统设置", padding="15")
        sys_frame.pack(fill=tk.X, pady=10)
        
        # 开机自启动：只显示 Windows 当前用户实际状态。
        self.autostart_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            sys_frame, text="开机自动启动", variable=self.autostart_var,
            command=self._toggle_autostart,
        ).pack(anchor=tk.W)
        self.autostart_status_var = tk.StringVar(value="正在读取 Windows 实际状态…")
        ttk.Label(
            sys_frame, textvariable=self.autostart_status_var,
            wraplength=600, foreground="#666666",
        ).pack(anchor=tk.W, pady=(2, 8))

        self.close_preference_var = tk.StringVar(value="监控中关闭窗口：每次询问")
        ttk.Label(
            sys_frame, textvariable=self.close_preference_var,
            wraplength=600,
        ).pack(anchor=tk.W)
        ttk.Button(
            sys_frame, text="清除关闭选择记忆", command=self._clear_close_preference,
        ).pack(anchor=tk.W, pady=(4, 4))
        self.lifecycle_message_var = tk.StringVar(value="")
        ttk.Label(
            sys_frame, textvariable=self.lifecycle_message_var,
            wraplength=600, foreground="#b42318",
        ).pack(anchor=tk.W, pady=(2, 4))

        # 主题设置
        ttk.Button(sys_frame, text="🎨 主题设置", command=self._configure_theme).pack(anchor=tk.W, pady=(5, 0))
        
        # === AI 智能过滤 ===
        ai_frame = ttk.LabelFrame(main_frame, text="🤖 AI 智能过滤", padding="15")
        ai_frame.pack(fill=tk.X, pady=10)
        
        self.ai_enable_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(ai_frame, text="启用 AI 智能分析 (二次筛选)", variable=self.ai_enable_var).pack(anchor=tk.W)
        row = ttk.Frame(ai_frame)
        row.pack(fill=tk.X, pady=5)
        ttk.Label(row, text="API URL:").pack(side=tk.LEFT)
        self.ai_url_var = tk.StringVar(value="")
        self.ai_url_combo = ttk.Entry(row, textvariable=self.ai_url_var, width=60)
        self.ai_url_combo.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        row = ttk.Frame(ai_frame)
        row.pack(fill=tk.X, pady=5)
        ttk.Label(row, text="API Key:").pack(side=tk.LEFT)
        self.ai_key_var = tk.StringVar(value="")
        self.ai_key_combo = ttk.Entry(row, textvariable=self.ai_key_var, width=50, show="*")
        self.ai_key_combo.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        self.ai_show_key = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="显示", variable=self.ai_show_key,
                        command=lambda:self.ai_key_combo.config(show='' if self.ai_show_key.get() else '*')).pack(side=tk.LEFT)
        row = ttk.Frame(ai_frame)
        row.pack(fill=tk.X, pady=5)
        ttk.Label(row, text="模型:").pack(side=tk.LEFT)
        self.ai_model_var = tk.StringVar(value="")
        self.ai_model_combo = ttk.Combobox(row, textvariable=self.ai_model_var, values=[], state='readonly', width=32)
        self.ai_model_combo.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        self.ai_models_btn = ttk.Button(row, text="获取模型", command=self._fetch_ai_models)
        self.ai_models_btn.pack(side=tk.LEFT, padx=5)
        self.ai_test_btn = ttk.Button(row, text="测试可用性", command=self._test_ai_connection)
        self.ai_test_btn.pack(side=tk.LEFT, padx=5)
        ttk.Label(ai_frame, text="AI 筛选标准（会完整外发，可编辑）：").pack(anchor=tk.W, pady=(5, 0))
        self.ai_prompt_text = tk.Text(ai_frame, height=9, width=70, wrap=tk.WORD, undo=True)
        self.ai_prompt_text.pack(fill=tk.BOTH, expand=True, pady=5)
        self.ai_status_var = tk.StringVar(value="AI 默认关闭；填写完整端点、Key、模型和可见筛选标准后再启用。")
        ttk.Label(ai_frame, textvariable=self.ai_status_var, wraplength=580, foreground='#555').pack(anchor=tk.W, pady=5)
        ttk.Label(ai_frame, text="请填写完整的 /chat/completions 或 /messages 端点；不会自动拼接或回退地址。模型列表仅表示接口可见。",
                  wraplength=580, foreground='#888').pack(anchor=tk.W)
        ttk.Label(ai_frame, text="测试会发送一次简短模型请求，可能消耗少量额度。", foreground='#888').pack(anchor=tk.W)
        ttk.Button(ai_frame, text="保存 AI 配置", command=self._save_ai_config).pack(anchor=tk.W, pady=5)
        self._ai_api_busy = False
        self.ai_url_var.trace_add('write', self._invalidate_ai_models)
        self.ai_key_var.trace_add('write', self._invalidate_ai_models)

        # === 运行控制 ===
        ctrl_frame = ttk.LabelFrame(main_frame, text="🎮 运行控制", padding="15")
        ctrl_frame.pack(fill=tk.X, pady=10)
        
        # 间隔
        interval_inner = ttk.Frame(ctrl_frame)
        interval_inner.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(interval_inner, text="自动检索间隔:").pack(side=tk.LEFT)
        self.interval_var = tk.StringVar(value=str(self.DEFAULT_INTERVAL))
        ttk.Spinbox(interval_inner, from_=5, to=120, width=5, textvariable=self.interval_var).pack(side=tk.LEFT, padx=5)
        ttk.Label(interval_inner, text="分钟").pack(side=tk.LEFT)
        
        # 按钮 (使用自定义样式)
        btn_frame = tk.Frame(ctrl_frame, bg=self.colors['card'])
        btn_frame.pack(fill=tk.X, pady=(5, 0))
        
        # 启动按钮 - 绿色
        self.start_btn = tk.Button(
            btn_frame, text="▶ 启动监控", command=self._start_monitor,
            font=("Microsoft YaHei", 11, "bold"), 
            bg="#22c55e", fg="white", activebackground="#16a34a",
            relief=tk.FLAT, cursor="hand2", padx=20, pady=8
        )
        self.start_btn.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)
        
        # 停止按钮 - 红色
        self.stop_btn = tk.Button(
            btn_frame, text="■ 停止", command=self._stop_monitor,
            font=("Microsoft YaHei", 11, "bold"), state=tk.DISABLED,
            bg="#ef4444", fg="white", activebackground="#dc2626",
            disabledforeground="#888", relief=tk.FLAT, cursor="hand2", padx=20, pady=8
        )
        self.stop_btn.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)
        
        # 立即检索按钮 - 蓝色
        self.once_btn = tk.Button(
            btn_frame, text="🔍 立即检索", command=self._crawl_once,
            font=("Microsoft YaHei", 10, "bold"),
            bg="#3b82f6", fg="white", activebackground="#2563eb",
            relief=tk.FLAT, cursor="hand2", padx=15, pady=8
        )
        self.once_btn.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)
        
        # 清除历史按钮 - 灰色
        self.clear_btn = tk.Button(
            btn_frame, text="🗑️ 清除历史", command=self._clear_history,
            font=("Microsoft YaHei", 10),
            bg="#6b7280", fg="white", activebackground="#4b5563",
            relief=tk.FLAT, cursor="hand2", padx=15, pady=8
        )
        self.clear_btn.pack(side=tk.LEFT, padx=5, expand=True, fill=tk.X)
        
        # === 日志 ===
        log_frame = ttk.LabelFrame(main_frame, text="📋 实时日志", padding="10")
        log_frame.pack(fill=tk.BOTH, expand=True, pady=10)
        
        # 日志工具栏
        log_toolbar = tk.Frame(log_frame, bg=self.colors['card'])
        log_toolbar.pack(fill=tk.X, pady=(0, 5))
        
        # 弹出独立窗口按钮
        self.popout_btn = tk.Button(
            log_toolbar, text="📤 独立窗口", command=self._open_log_window,
            font=("Microsoft YaHei", 9),
            bg="#8b5cf6", fg="white", activebackground="#7c3aed",
            relief=tk.FLAT, cursor="hand2", padx=10, pady=3
        )
        self.popout_btn.pack(side=tk.LEFT, padx=2)
        
        # 清除日志按钮
        self.clear_log_btn = tk.Button(
            log_toolbar, text="🗑️ 清除日志", command=self._clear_log,
            font=("Microsoft YaHei", 9),
            bg="#6b7280", fg="white", activebackground="#4b5563",
            relief=tk.FLAT, cursor="hand2", padx=10, pady=3
        )
        self.clear_log_btn.pack(side=tk.LEFT, padx=2)
        
        self.log_text = scrolledtext.ScrolledText(
            log_frame, height=15, font=("Consolas", 10), 
            bg=self.colors['light'], fg=self.colors['text'],
            insertbackground=self.colors['accent'],
            selectbackground=self.colors['accent'],
            state='normal'
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)
        
        # 独立日志窗口引用（用于同步日志）
        self.log_window = None
        self.log_window_text = None
        
        # 处理鼠标滚轮事件 - 防止冒泡到主界面
        def on_log_mousewheel(event):
            self.log_text.yview_scroll(int(-1*(event.delta/120)), "units")
            return "break"  # 阻止事件继续传播
        
        # 直接绑定到log_text和其子组件
        self.log_text.bind("<MouseWheel>", on_log_mousewheel)
        # 同时绑定内部的text widget (ScrolledText包含一个内部Frame)
        for child in self.log_text.winfo_children():
            child.bind("<MouseWheel>", on_log_mousewheel)
        
        # === 底部状态栏 (带实时时钟) ===
        self.footer_frame = tk.Frame(main_frame, bg=self.colors['bg'], height=50)
        self.footer_frame.pack(fill=tk.X, side=tk.BOTTOM, pady=(10, 0))
        self.footer_frame.pack_propagate(False)
        
        # 左侧状态
        self.status_var = tk.StringVar(value="🟢 系统就绪")
        self.status_label = tk.Label(
            self.footer_frame, textvariable=self.status_var, 
            font=("Microsoft YaHei", 10, "bold"),
            bg=self.colors['bg'], fg="#4ade80", 
            padx=15
        )
        self.status_label.pack(side=tk.LEFT, pady=10)
        
        # 右侧时钟
        self.clock_var = tk.StringVar()
        self.clock_label = tk.Label(
            self.footer_frame, textvariable=self.clock_var,
            font=("Consolas", 11),
            bg=self.colors['bg'], fg="#8892a6"
        )
        self.clock_label.pack(side=tk.RIGHT, padx=15, pady=10)
        
        # 更新时钟
        def update_clock():
            if self._closing:
                return
            self.clock_var.set(datetime.now().strftime("TIME: %Y-%m-%d %H:%M:%S"))
            self._clock_after = self.root.after(1000, update_clock)
        update_clock()
        
        # 中间分隔符
        self.footer_sep = tk.Frame(self.footer_frame, bg=self.colors['light'], width=2)
        self.footer_sep.pack(side=tk.RIGHT, fill=tk.Y, pady=8)
        
        # === 添加悬停提示 ===
        ToolTip(self.start_btn, "启动后台自动监控：\n1. 定期爬取所有启用的网站\n2. 自动筛选新信息\n3. 发送邮件通知\n4. 循环执行")
        ToolTip(self.stop_btn, "停止后台监控任务")
        ToolTip(self.once_btn, "立即执行一次完整的爬取和筛选任务，\n不进入循环，适合测试或手动更新。")
        ToolTip(self.clear_btn, "清除数据库中的历史记录。\n清除后，下次检索会将所有信息视为'新信息'并重新发送通知。")
        
        # 初始化联系人列表显示
        self._update_contact_listbox()
    
    def log(self, message: str):
        """直接在主线程记录日志"""
        message = self.application.redact_sensitive(message)
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_line = f"[{timestamp}] {message}"
        try:
            # 判断用户是否在日志底部附近（只有在底部才自动滚动）
            try:
                yview = self.log_text.yview()
                is_near_bottom = yview[1] >= 0.95  # 如果滚动位置在95%以下，认为在底部
            except:
                is_near_bottom = True
            
            self.log_text.insert(tk.END, log_line + "\n")
            if is_near_bottom:
                self.log_text.see(tk.END)
            
            # 同步到独立窗口
            if hasattr(self, 'log_window_text') and self.log_window_text is not None:
                try:
                    # 独立窗口也检测滚动位置
                    try:
                        yview2 = self.log_window_text.yview()
                        is_near_bottom2 = yview2[1] >= 0.95
                    except:
                        is_near_bottom2 = True
                    
                    self.log_window_text.insert(tk.END, log_line + "\n")
                    if is_near_bottom2:
                        self.log_window_text.see(tk.END)
                except:
                    pass
            self.root.update_idletasks()
        except:
            pass
        try:
            with open(self.LOG_FILE, 'a', encoding='utf-8') as f:
                f.write(log_line + "\n")
        except:
            pass
    
    def queue_log(self, message: str):
        """从后台线程安全地记录日志（加入队列）"""
        message = self.application.redact_sensitive(message)
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_line = f"[{timestamp}] {message}"
        self.log_queue.put(log_line)
        # 写入文件
        try:
            with open(self.LOG_FILE, 'a', encoding='utf-8') as f:
                f.write(log_line + "\n")
        except:
            pass
    
    def _process_log_queue(self):
        """处理日志队列，在主线程中显示日志"""
        if self._closing:
            return
        try:
            while True:
                callback, args = self.ui_queue.get_nowait()
                if not self._closing:
                    callback(*args)
        except queue.Empty:
            pass
        except Exception:
            # 单个界面回调异常不能中止日志队列或停止后续生命周期通知。
            pass
        try:
            while True:
                try:
                    log_line = self.log_queue.get_nowait()
                    
                    # 判断用户是否在日志底部附近（只有在底部才自动滚动）
                    try:
                        yview = self.log_text.yview()
                        is_near_bottom = yview[1] >= 0.95
                    except:
                        is_near_bottom = True
                    
                    self.log_text.insert(tk.END, log_line + "\n")
                    if is_near_bottom:
                        self.log_text.see(tk.END)
                    
                    # 同步到独立窗口
                    if hasattr(self, 'log_window_text') and self.log_window_text is not None:
                        try:
                            # 独立窗口也检测滚动位置
                            try:
                                yview2 = self.log_window_text.yview()
                                is_near_bottom2 = yview2[1] >= 0.95
                            except:
                                is_near_bottom2 = True
                            
                            self.log_window_text.insert(tk.END, log_line + "\n")
                            if is_near_bottom2:
                                self.log_window_text.see(tk.END)
                        except:
                            pass
                except:
                    break
        except:
            pass
        # 每100ms检查一次队列；退出时由 _quit_app 明确取消。
        self._queue_after = self.root.after(100, self._process_log_queue)
    
    def _update_email_listbox(self):
        self.email_listbox.delete(0, tk.END)
        for i, cfg in enumerate(self.email_configs):
            display = f"{cfg['provider']}: {cfg['sender']} → {cfg['receiver']}"
            self.email_listbox.insert(tk.END, display)
    
    def _add_email(self):
        dialog = EmailConfigDialog(self.root, application=self.application)
        result = dialog.show()
        if result:
            self.email_configs.append(result)
            self._update_email_listbox()
            self.log(f"添加邮箱: {result['sender']}")
    
    def _edit_email(self):
        selection = self.email_listbox.curselection()
        if not selection:
            messagebox.showwarning("提示", "请先选择一个邮箱")
            return
        idx = selection[0]
        dialog = EmailConfigDialog(self.root, self.email_configs[idx], application=self.application)
        result = dialog.show()
        if result:
            self.email_configs[idx] = result
            self._update_email_listbox()
            self.log(f"更新邮箱: {result['sender']}")
    
    def _delete_email(self):
        selection = self.email_listbox.curselection()
        if not selection:
            messagebox.showwarning("提示", "请先选择一个邮箱")
            return
        idx = selection[0]
        email = self.email_configs[idx]['sender']
        if messagebox.askyesno("确认", f"确定删除邮箱 {email}?"):
            del self.email_configs[idx]
            self._update_email_listbox()
            self.log(f"删除邮箱: {email}")
    
    def _test_email(self):
        selection = self.email_listbox.curselection()
        if not selection:
            messagebox.showwarning("提示", "请先选择一个邮箱进行测试")
            return
        cfg = self.email_configs[selection[0]]
        self.log("准备验证邮件渠道；完整收件信息不写入验证记录")
        pending = self.application.test_notification("email", cfg)
        if pending.get("status") == "consent_required":
            if not messagebox.askyesno("确认真实渠道验证", pending["message"], parent=self.root):
                return

        def test_thread():
            try:
                result = self.application.test_notification("email", cfg, consent=True)
                if result is None:
                    return
                self.root.after(0, self._refresh_notification_channel_status)
                if result["ok"]:
                    self.root.after(0, lambda: self.log(f"📨 {result['message']}"))
                    self.root.after(0, lambda: messagebox.showinfo(
                        result["status_label"], result["message"]))
                else:
                    self.root.after(0, lambda: self.log(f"❌ {result['message']}"))
            except Exception as error:
                safe = redact_text(str(error), [cfg.get("password", "")])
                self.root.after(0, lambda: self.log(f"❌ 发送失败: {safe}"))

        threading.Thread(target=test_thread, daemon=True).start()

    def _manage_sites(self):
        """管理网站；校验与落盘统一经过桌面 Module。"""
        dialog = SiteManagerDialog(self.root, self.enabled_sites, self.custom_sites)
        result = dialog.show()
        if result:
            try:
                saved = self.application.save_sources(
                    result['enabled_sites'], result['custom_sites'])
            except (OSError, TypeError, ValueError) as error:
                self.log(f"保存网站配置失败: {error}")
                messagebox.showerror("来源配置未保存", str(error), parent=self.root)
                return
            self.enabled_sites = saved['enabled_sites']
            self.custom_sites = saved['custom_sites']
            self.log(f"更新网站配置: 启用 {len(self.enabled_sites)} 个内置, {len(self.custom_sites)} 个自定义")
            self._refresh_source_status()

    def _refresh_source_status(self):
        """界面只展示桌面 Module 的公开来源状态，不读取核心内部。"""
        if not hasattr(self, 'source_summary_var'):
            return
        try:
            status = self.application.source_status()
        except Exception as error:
            self.source_summary_var.set("来源状态读取失败")
            self.source_detail_var.set(str(error))
            return
        self.source_summary_var.set(status['summary'])
        recent = [source for source in status['sources'] if source['last_attempt_at']]
        attention = [
            source for source in status['sources']
            if source['state'] in ('failed', 'partial', 'invalid')
        ]
        if attention:
            # 所有失败、部分及无效登记都完整可见，不能因固定三条上限而隐藏。
            attention_ids = {source['source_id'] for source in attention}
            ordinary = [source for source in recent if source['source_id'] not in attention_ids]
            displayed = attention + ordinary[:max(0, 3 - len(attention))]
            omitted = len(status['sources']) - len(displayed)
        else:
            displayed = (recent or status['sources'])[:3]
            omitted = len(recent or status['sources']) - len(displayed)
        lines = [f"{source['name']}：{source['message']}" for source in displayed]
        if omitted:
            lines.append(f"其余 {omitted} 个正常或未运行来源未展开。")
        self.source_detail_var.set(
            "\n".join(lines) if lines else
            "尚未配置有效来源。请在网站源管理中添加并保存自定义网站，或启用内置网站。"
        )

    def _show_run_configuration_error(self, message):
        """GUI 与 CLI 展示同一 Module 配置错误，不用弹窗阻断自动冒烟。"""
        self.source_detail_var.set(message)
        self.status_var.set("配置错误：请查看网站源配置中的操作提示")

    def _update_contact_listbox(self):
        """更新联系人列表显示 - 使用Checkbutton"""
        # 清除旧的内容
        for widget in self.contact_inner_frame.winfo_children():
            widget.destroy()
        
        # 清除旧的listbox
        self.contact_listbox.delete(0, tk.END)
        self.contact_vars = []
        
        for idx, contact in enumerate(self.contacts):
            # 创建每行的框架
            row_frame = ttk.Frame(self.contact_inner_frame)
            row_frame.pack(fill=tk.X, pady=2)
            
            # 创建BooleanVar
            var = tk.BooleanVar(value=contact.get('enabled', True))
            self.contact_vars.append(var)
            
            # 配置方式图标
            methods = []
            if contact.get('email'):
                methods.append("📧")
            if contact.get('phone'):
                methods.append("📱")
            if contact.get('wechat_token'):
                methods.append("💬")
            method_str = " ".join(methods) if methods else "无配置"
            
            # 创建Checkbutton
            cb = ttk.Checkbutton(
                row_frame, 
                text=f"{contact['name']} ({method_str})",
                variable=var,
                command=lambda i=idx, v=var: self._toggle_contact_enabled(i, v)
            )
            cb.pack(side=tk.LEFT, padx=5)
            
            # 同时在隐藏的listbox中添加（用于编辑/删除选择）
            self.contact_listbox.insert(tk.END, contact['name'])
        
        # 更新canvas滚动区域
        self.contact_inner_frame.update_idletasks()
        self.contact_canvas.config(scrollregion=self.contact_canvas.bbox("all"))
    
    def _toggle_contact_enabled(self, idx, var):
        """切换联系人启用状态"""
        if idx < len(self.contacts):
            previous = self.contacts[idx].get('enabled', True)
            desired = var.get()
            self.contacts[idx]['enabled'] = desired
            if not self._save_config():
                self.contacts[idx]['enabled'] = previous
                var.set(previous)
                self._update_contact_listbox()
                return
            status = "启用" if desired else "禁用"
            self.log(f"联系人 {self.contacts[idx]['name']} 已{status}")
    
    def _on_contact_select(self, event=None):
        """联系人选中时显示详情"""
        selection = self.contact_listbox.curselection()
        if not selection:
            self.contact_detail.config(text="")
            return
        
        idx = selection[0]
        contact = self.contacts[idx]
        
        details = []
        if contact.get('email'):
            details.append(f"📧 {contact['email'].get('address', '')}")
        if contact.get('phone'):
            details.append(f"📱 {contact['phone']}")
        if contact.get('wechat_token'):
            details.append("💬 PushPlus Token：已配置（已遮蔽）")
        
        self.contact_detail.config(text="  |  ".join(details) if details else "暂无配置")
    
    def _add_contact(self):
        """添加联系人"""
        dialog = ContactConfigDialog(self.root)
        self.root.wait_window(dialog)
        if dialog.result:
            self.contacts.append(dialog.result)
            self._update_contact_listbox()
            if not self._save_config():
                self.contacts.pop()
                self._update_contact_listbox()
                return
            self.log(f"添加联系人: {dialog.result['name']}")
    
    def _edit_contact(self):
        """编辑联系人"""
        if not self.contacts:
            messagebox.showwarning("提示", "暂无联系人")
            return
        
        # 如果只有一个联系人，直接编辑
        if len(self.contacts) == 1:
            idx = 0
        else:
            # 弹出选择对话框
            names = [c['name'] for c in self.contacts]
            idx = self._select_contact_dialog("选择要编辑的联系人", names)
            if idx is None:
                return
        
        contact = self.contacts[idx]
        dialog = ContactConfigDialog(self.root, contact)
        self.root.wait_window(dialog)
        if dialog.result:
            previous = copy.deepcopy(self.contacts[idx])
            self.contacts[idx] = dialog.result
            self._update_contact_listbox()
            if not self._save_config():
                self.contacts[idx] = previous
                self._update_contact_listbox()
                return
            self.log(f"更新联系人: {dialog.result['name']}")
    
    def _delete_contact(self):
        """删除联系人"""
        if not self.contacts:
            messagebox.showwarning("提示", "暂无联系人")
            return
        
        # 如果只有一个联系人，直接选中
        if len(self.contacts) == 1:
            idx = 0
        else:
            # 弹出选择对话框
            names = [c['name'] for c in self.contacts]
            idx = self._select_contact_dialog("选择要删除的联系人", names)
            if idx is None:
                return
        
        contact = self.contacts[idx]
        if messagebox.askyesno("确认删除", f"确定要删除联系人 '{contact['name']}' 吗？"):
            del self.contacts[idx]
            self._update_contact_listbox()
            if not self._save_config():
                self.contacts.insert(idx, contact)
                self._update_contact_listbox()
                return
            self.log(f"删除联系人: {contact['name']}")
    
    def _select_contact_dialog(self, title, names):
        """弹出选择联系人对话框，返回选中的索引"""
        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.geometry("300x200")
        dialog.resizable(False, False)
        dialog.transient(self.root)
        dialog.grab_set()
        
        # 居中
        x = self.root.winfo_x() + (self.root.winfo_width() - 300) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - 200) // 2
        dialog.geometry(f"+{x}+{y}")
        
        result = [None]
        
        ttk.Label(dialog, text=title, font=('微软雅黑', 10)).pack(pady=10)
        
        listbox = tk.Listbox(dialog, font=('微软雅黑', 10), height=5)
        listbox.pack(fill=tk.BOTH, expand=True, padx=20, pady=5)
        for name in names:
            listbox.insert(tk.END, name)
        
        def on_select():
            sel = listbox.curselection()
            if sel:
                result[0] = sel[0]
                dialog.destroy()
            else:
                messagebox.showwarning("提示", "请选择一个联系人")
        
        def on_cancel():
            dialog.destroy()
        
        btn_frame = ttk.Frame(dialog)
        btn_frame.pack(pady=10)
        ttk.Button(btn_frame, text="确定", command=on_select).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="取消", command=on_cancel).pack(side=tk.LEFT, padx=10)
        
        dialog.wait_window()
        return result[0]

    def _configure_email(self):
        """打开邮箱配置对话框"""
        previous = copy.deepcopy(self.email_configs)
        dialog = EmailConfigDialog(
            self.root, self.email_configs, application=self.application,
            on_tested=self._refresh_notification_channel_status)
        self.root.wait_window(dialog)
        if dialog.result is not None:
            self.email_configs = dialog.result
            if not self._save_config():
                self.email_configs = previous
                self._update_notify_status()
                return
            self._update_notify_status()
            self.log(f"邮箱配置已保存 ({len(self.email_configs)} 个邮箱)")

    def _configure_sms(self):
        """打开短信配置对话框"""
        previous = copy.deepcopy(self.sms_config)
        dialog = SMSConfigDialog(
            self.root, self.sms_config, application=self.application,
            on_tested=self._refresh_notification_channel_status)
        self.root.wait_window(dialog)
        if dialog.result:
            self.sms_config = dialog.result
            if not self._save_config():
                self.sms_config = previous
                self._update_notify_status()
                return
            self._update_notify_status()
            self.log("短信配置已保存")
    
    def _configure_wechat(self):
        """打开微信配置对话框"""
        previous = copy.deepcopy(self.wechat_config)
        dialog = WeChatConfigDialog(
            self.root, self.wechat_config, application=self.application,
            on_tested=self._refresh_notification_channel_status)
        self.root.wait_window(dialog)
        if dialog.result:
            self.wechat_config = dialog.result
            if not self._save_config():
                self.wechat_config = previous
                self._update_notify_status()
                return
            self._update_notify_status()
            self.log("微信配置已保存")
    
    def _configure_voice(self):
        """打开语音电话配置对话框"""
        previous = copy.deepcopy(self.voice_config)
        dialog = VoiceConfigDialog(
            self.root, self.voice_config, application=self.application,
            on_tested=self._refresh_notification_channel_status)
        self.root.wait_window(dialog)
        if dialog.result:
            self.voice_config = dialog.result
            if not self._save_config():
                self.voice_config = previous
                self._update_notify_status()
                return
            self._update_notify_status()
            self.log("语音电话配置已保存")
    
    def _sync_autostart_from_system(self):
        status = self.application.autostart_status()
        if status["state_known"]:
            self.auto_start_enabled = status["enabled"]
            self.autostart_var.set(status["enabled"])
        self.autostart_status_var.set(status["message"])
        if not status["ok"]:
            self.log(f"❌ {status['message']}")
        return status

    def _toggle_autostart(self):
        """仅在用户点击后修改；失败按真实读回值恢复复选框并提示。"""
        requested = self.autostart_var.get()
        previous = self.auto_start_enabled
        try:
            result = self.application.set_autostart(requested, user_initiated=True)
        except Exception as error:
            result = {
                "ok": False, "state_known": False, "enabled": None,
                "message": f"Windows 自启动操作异常，复选框已恢复；请检查实际状态：{error}",
            }
        actual = result["enabled"] if result["state_known"] else previous
        self.auto_start_enabled = actual
        self.autostart_var.set(actual)
        self.autostart_status_var.set(result["message"])
        if result["ok"]:
            self.log(f"✅ {result['message']}")
            self.lifecycle_message_var.set("")
        else:
            self.log(f"❌ {result['message']}")
            self.lifecycle_message_var.set(result["message"])
            messagebox.showerror("开机自启动未更改", result["message"], parent=self.root)
    
    def _show_about_dialog(self):
        """显示关于对话框"""
        import webbrowser
        
        about_window = tk.Toplevel(self.root)
        about_window.title("关于")
        about_window.geometry("520x560")
        about_window.minsize(480, 480)
        about_window.resizable(True, True)
        about_window.transient(self.root)
        about_window.grab_set()
        
        # 居中显示
        about_window.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - 520) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - 560) // 2
        about_window.geometry(f"+{x}+{y}")
        
        # 主框架（带滚动）
        main_frame = ttk.Frame(about_window, padding=20)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # Logo/标题
        title_label = ttk.Label(main_frame, text="📊 招标监控系统", 
                                font=("Microsoft YaHei", 18, "bold"))
        title_label.pack(pady=(0, 5))
        
        # 版本、构建通道和提交全部来自桌面 Module 的同一份版本身份。
        version = self.application.version_info()
        version_label = ttk.Label(main_frame, text=f"版本：{version['display_version']}",
                                  font=("Microsoft YaHei", 11))
        version_label.pack(pady=(0, 5))
        build_label = "开发构建" if version["development"] else "正式构建"
        ttk.Label(main_frame, text=f"构建类型：{build_label}",
                  font=("Microsoft YaHei", 10)).pack(pady=(0, 5))
        if version["development"]:
            ttk.Label(
                main_frame, text=f"完整提交：{version['commit'] or '未知'}",
                font=("Microsoft YaHei", 9), wraplength=450, justify=tk.LEFT,
            ).pack(pady=(0, 10), fill=tk.X)
        
        # 分隔线
        ttk.Separator(main_frame, orient='horizontal').pack(fill=tk.X, pady=10)
        
        # ===== 项目信息 =====
        project_frame = ttk.LabelFrame(main_frame, text="项目信息", padding=10)
        project_frame.pack(fill=tk.X, pady=5)
        
        ttk.Label(
            project_frame, text="发布方 Fork：github.com/wangyongjing0128/BidMonitor-AI",
            font=("Microsoft YaHei", 9), wraplength=450, justify=tk.LEFT,
        ).pack(anchor=tk.W, fill=tk.X)
        ttk.Label(project_frame, text="许可证: MIT License", font=("Microsoft YaHei", 10)).pack(anchor=tk.W)
        
        # 版权信息
        copyright_label = ttk.Label(main_frame, text="© 2025 BidMonitor 开源项目", 
                                    font=("Microsoft YaHei", 9), foreground="#888")
        copyright_label.pack(pady=(5, 0))
        
        # 关闭按钮
        ttk.Button(main_frame, text="关闭", command=about_window.destroy, width=10).pack(pady=15)
    
    def _close_data_file_logs(self):
        """Release this data directory's persistent logs before Windows deletion/restart."""
        import logging
        root_logger = logging.getLogger()
        for handler in list(root_logger.handlers):
            if not isinstance(handler, logging.FileHandler):
                continue
            try:
                same_file = (os.path.realpath(handler.baseFilename)
                             == os.path.realpath(self.LOG_FILE))
            except (OSError, ValueError):
                same_file = False
            if same_file:
                root_logger.removeHandler(handler)
                handler.close()

    def _restore_data_file_log(self):
        """Reopen only this GUI's log after a refused/failed delete; avoid duplicates."""
        import logging
        root_logger = logging.getLogger()
        for handler in root_logger.handlers:
            if (isinstance(handler, logging.FileHandler)
                    and os.path.realpath(handler.baseFilename) == os.path.realpath(self.LOG_FILE)
                    and handler.stream is not None):
                return
        handler = logging.FileHandler(self.LOG_FILE, encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        handler.addFilter(SecretRedactionFilter(self.application.redact_sensitive))
        root_logger.addHandler(handler)

    def _data_protection_error(self, action, error):
        safe = self.application.redact_sensitive(str(error))
        self.log(f"{action}失败：{safe}")
        messagebox.showerror(f"{action}失败", safe, parent=self.root)

    def _data_protection_busy(self):
        if self.application.lifecycle_status()["busy"]:
            messagebox.showinfo(
                "请先停止监控", "请先停止检索/监控并等待当前任务结束，再执行恢复或彻底删除。",
                parent=self.root,
            )
            return True
        return False

    def _create_local_backup(self):
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="创建不含秘密的本机备份", defaultextension=".zip",
            filetypes=[("桌面版备份", "*.zip")],
        )
        if not destination:
            return
        try:
            result = self.application.create_backup(destination)
        except Exception as error:
            self._data_protection_error("创建备份", error)
            return
        self.log("本机备份已创建并通过独立验证；不包含 Windows 凭据或认证材料")
        messagebox.showinfo(
            "备份完成",
            f"备份已创建并验证：{result['backup_file']}\n\n"
            "包含普通配置和一致性 SQLite 数据库，不含 Windows 凭据或认证材料。",
            parent=self.root,
        )

    def _restore_local_backup(self):
        if self._data_protection_busy():
            return
        backup = filedialog.askopenfilename(
            parent=self.root, title="选择要验证和恢复的备份",
            filetypes=[("桌面版备份", "*.zip")],
        )
        if not backup:
            return
        try:
            verified = self.application.verify_backup(backup)
        except Exception as error:
            self._data_protection_error("验证备份", error)
            return
        if verified.get("database") and verified.get("configuration"):
            scope = (
                f"选定备份有效，包含 {verified['database']['notice_count']} 条公告。\n\n"
                f"恢复将替换当前目录 {self.application.home} 中的普通配置和数据库。"
            )
        elif verified.get("configuration"):
            scope = (
                "选定备份有效，包含普通配置（不含数据库）。\n\n"
                f"恢复只替换当前目录 {self.application.home} 中的普通配置，现有数据库保持不变。"
            )
        else:
            scope = (
                f"选定备份有效，包含 {verified['database']['notice_count']} 条公告（不含普通配置）。\n\n"
                f"恢复只替换当前目录 {self.application.home} 中的数据库，现有普通配置保持不变。"
            )
        confirmed = messagebox.askyesno(
            "明确确认恢复",
            scope +
            "执行前会保护现有数据，失败时自动回滚。\n\n"
            "备份不含秘密；恢复并重启后，AI、邮箱和通知秘密需要重新授权。\n\n"
            "是否明确确认恢复？",
            parent=self.root,
        )
        try:
            result = self.application.restore_backup(backup, confirmed=confirmed)
        except Exception as error:
            self._data_protection_error("恢复备份", error)
            return
        if result["status"] != "restored":
            return
        self.log(result["message"])
        messagebox.showinfo("恢复完成", result["message"], parent=self.root)
        # 旧窗口仍持有恢复前内存配置；关闭以避免下一次保存将其写回。
        self._quit_app()

    def _export_redacted_diagnostics(self):
        destination = filedialog.asksaveasfilename(
            parent=self.root, title="导出已遮蔽诊断", defaultextension=".json",
            filetypes=[("JSON 诊断", "*.json")],
        )
        if not destination:
            return
        try:
            result = self.application.export_diagnostics(destination)
        except Exception as error:
            self._data_protection_error("导出诊断", error)
            return
        self.log("诊断已导出；秘密和认证材料已遮蔽，历史公告未清理")
        messagebox.showinfo(
            "诊断已导出", f"已导出：{result}\n秘密已遮蔽；未自动清理历史公告。",
            parent=self.root,
        )

    def _delete_all_desktop_data(self):
        if self._data_protection_busy():
            return
        pending = self.application.delete_all_data()
        confirmation = simpledialog.askstring(
            "独立确认彻底删除",
            prompt=(
                f"此操作只彻底删除选定桌面数据目录：{pending['data_home']}\n\n"
                "公告、普通配置、日志和该目录内其他内容将不可恢复；"
                "其他应用上下文和 Windows 凭据不受影响。\n\n"
                f"请输入完整短语：{pending['required_confirmation']}"
            ),
            parent=self.root,
        )
        if confirmation is None:
            return
        if confirmation != pending["required_confirmation"]:
            messagebox.showwarning(
                "确认短语不匹配", "未删除任何内容。确认短语必须与提示完全一致。", parent=self.root)
            return
        # Windows 不能彻底删除仍由 FileHandler 打开的文件；只关闭本目录日志。
        # 应用与托盘在确认成功前保持原状态；Module 拒绝时立即重开日志。
        self._close_data_file_logs()
        try:
            result = self.application.delete_all_data(confirmation=confirmation)
        except Exception as error:
            self._restore_data_file_log()
            self._data_protection_error("彻底删除", error)
            return
        if result["status"] == "confirmation_required":
            self._restore_data_file_log()
            messagebox.showwarning(
                "确认短语不匹配", "未删除任何内容。确认短语必须与提示完全一致。", parent=self.root)
            return
        messagebox.showinfo("删除完成", result["message"], parent=self.root)
        # 统一退出可避免关闭后的日志或配置动作重新创建刚删除的数据目录。
        self._quit_app()

    def _create_menu_bar(self):
        """创建菜单栏"""
        # 创建菜单栏
        self.menubar = tk.Menu(self.root)
        self.root.config(menu=self.menubar)
        
        # 直接添加三个独立的菜单项
        from .desktop_tools import show_history, show_rules
        self.menubar.add_command(label="历史结果", command=lambda: show_history(self))
        self.menubar.add_command(label="规则预览", command=lambda: show_rules(self))
        self.menubar.add_command(
            label="秘密凭据迁移", command=lambda: self._offer_credential_migration(show_status=True))
        data_menu = tk.Menu(self.menubar, tearoff=False)
        data_menu.add_command(label="创建并验证备份", command=self._create_local_backup)
        data_menu.add_command(label="验证并恢复备份", command=self._restore_local_backup)
        data_menu.add_command(label="导出诊断", command=self._export_redacted_diagnostics)
        data_menu.add_command(
            label="迁移旧通知账本",
            command=lambda: self._offer_notification_ledger_migration(show_status=True))
        data_menu.add_command(
            label="迁移 AI 三态记录",
            command=lambda: self._offer_ai_review_migration(show_status=True))
        data_menu.add_separator()
        data_menu.add_command(label="彻底删除数据", command=self._delete_all_desktop_data)
        self.menubar.add_cascade(label="数据管理", menu=data_menu)
        self.menubar.add_command(label="帮助", command=self._show_help)
        self.menubar.add_command(label="关于", command=self._show_about_dialog)
        self.menubar.add_command(label="检查更新", command=self._check_update)
    
    def _show_help(self):
        """打开帮助文档 (README.md)"""
        import os
        import subprocess
        
        readme = paths.project_root() / 'README.md'
        readme_file = str(readme) if readme.is_file() else None

        if readme_file:
            try:
                # Windows 下用默认程序打开
                os.startfile(readme_file)
                self.log(f"📖 已打开帮助文档: {readme_file}")
            except Exception as e:
                messagebox.showerror("错误", f"无法打开帮助文档: {e}")
        else:
            # 如果没有找到，提示用户
            messagebox.showinfo(
                "帮助", 
                "帮助文档 (README.md) 不存在。\n\n"
                "请在程序目录下创建 README.md 文件。"
            )
    
    def _check_update(self):
        """只有用户点击此菜单才启动更新 Adapter；启动和关于均不调用。"""
        dialog = getattr(self, "_update_dialog", None)
        if dialog is not None and dialog.winfo_exists():
            if getattr(self, "_update_in_progress", False):
                dialog.lift()
                return
        else:
            dialog = UpdateDialog(
                self.root, self.application, on_installer_launched=self._quit_app)
            self._update_dialog = dialog
        self._update_in_progress = True
        self._update_request = getattr(self, "_update_request", 0) + 1
        request = self._update_request
        dialog.show_checking()
        threading.Thread(
            target=self._update_request_worker, args=(request,), daemon=True,
            name="manual-release-check",
        ).start()

    def _update_request_worker(self, request):
        try:
            result = self.application.check_for_updates()
        except Exception as error:
            # 未知程序错误不能被伪装成“无新版”或服务器的非法响应。
            result = {
                "status": "check_failed",
                "message": "更新检查发生程序错误，无法确认是否有新版本。",
                "error": f"{type(error).__name__}: {error}",
            }
        try:
            self.root.after(0, lambda: self._complete_update_request(request, result))
        except tk.TclError:
            pass

    def _complete_update_request(self, request, result):
        if request != self._update_request:
            return
        self._update_in_progress = False
        dialog = getattr(self, "_update_dialog", None)
        if dialog is not None and dialog.winfo_exists():
            dialog.present(result)
    
    def _update_close_preference(self):
        status = self.application.lifecycle_status()
        if not status["close_action_remembered"]:
            message = "监控中关闭窗口：每次询问"
        elif status["close_action"] == "tray":
            message = "已记住：监控中关闭窗口转到系统托盘"
        else:
            message = "已记住：监控中关闭窗口停止并退出"
        self.close_preference_var.set(message)
        if status.get("close_preference_error"):
            self.lifecycle_message_var.set(
                "关闭选择记忆读取失败；本次监控中关闭将重新询问：" +
                status["close_preference_error"])

    def _clear_close_preference(self):
        try:
            result = self.application.clear_close_preference()
        except Exception as error:
            message = f"清除关闭选择记忆失败：{error}"
            self.lifecycle_message_var.set(message)
            messagebox.showerror("关闭选择记忆", message, parent=self.root)
            return
        self._update_close_preference()
        self.lifecycle_message_var.set("")
        self.log(result["message"])
    
    def _check_chrome_installed(self) -> bool:
        """兼容旧界面调用；真实检测由桌面 Module 的系统 Chrome Adapter 完成。"""
        return self.application.browser_status()['system_chrome_installed']

    def _check_selenium_available(self) -> dict:
        """返回旧控件所需字段，状态与文案完全来自桌面 Module。"""
        status = self.application.browser_status()
        return {
            'status': status['available'], 'code': status['code'], 'msg': status['message'],
        }
    
    def _update_selenium_status(self):
        """更新 Selenium 状态按钮样式"""
        if not hasattr(self, 'selenium_env_btn'):
            return
        
        check_result = self._check_selenium_available()
        is_available = check_result['status']
        
        if is_available:
            # 环境就绪 -> 绿色按钮，提示已就绪
            self.selenium_env_btn.config(
                text="✅ 浏览器启动已验证" if getattr(self, 'browser_runtime_checked', False) else "🛠️ Chrome 已安装·点击实测",
                fg="green",
                bg="#f0fdf4", # 浅绿背景
                state=tk.NORMAL # 允许再次点击测试
            )
        else:
            # 环境未就绪 -> 提示检测/安装
            self.selenium_env_btn.config(
                text="🛠️ 检测/安装环境",
                fg="black",
                bg="#f3f4f6", # 浅灰
                state=tk.NORMAL
            )
            
            # 强制禁用 Checkbox (再次确保)
            if self.use_selenium_var.get():
                self.use_selenium_var.set(False)

    def _open_chrome_download(self, consent=False):
        """只把用户的明确选择传给 Module；拒绝或取消不会打开页面。"""
        self.application.open_chrome_download(consent=consent)

    def _offer_chrome_download(self, message):
        consent = messagebox.askyesno(
            "系统 Chrome 不可用",
            f"{message}\n\n是否打开 Google Chrome 官方下载页面？",
            parent=self.root,
        )
        self._open_chrome_download(consent=consent)
        
    def _diagnose_selenium_env(self):
        """运行真实的系统 Chrome 环境诊断；普通采集不经过此路径。"""
        browser = self.application.browser_status()
        if not browser['system_chrome_installed']:
            self._offer_chrome_download(browser['message'])
            return
        if hasattr(self, 'selenium_env_btn'):
            self.selenium_env_btn.config(state=tk.DISABLED, text="⏳ 正在安装/测试...", fg="blue")
            
        self.log("🛠️ 开始环境诊断与自动配置...")
        
        def run_diagnostic():
            driver = None
            try:
                # 1. 尝试导入 & 安装驱动
                from selenium.webdriver.common.by import By
                self.queue_log("正在检查驱动并实测 Chrome 启动和页面渲染...")
                try:
                    from .crawler.selenium_crawler import SharedBrowserManager
                except ImportError:
                    from apps.desktop.bidmonitor_desktop.crawler.selenium_crawler import SharedBrowserManager
                driver = SharedBrowserManager._create_driver(20)
                if driver is None:
                    raise RuntimeError('无法启动 Chrome，请检查驱动和浏览器版本')
                
                # 简单访问测试
                driver.get("data:text/html,<html><body><h1>OK</h1></body></html>")
                if driver.find_element(By.TAG_NAME, 'h1').text != 'OK':
                    raise RuntimeError('浏览器页面渲染检查失败')
                
                self.root.after(0, lambda: self._on_diagnostic_success("测试通过！环境配置成功。"))
                
            except Exception as e:
                error = str(e)
                self.root.after(0, lambda: self._on_diagnostic_fail(error))
            finally:
                if driver:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                
        import threading
        threading.Thread(target=run_diagnostic, daemon=True).start()

    def _on_diagnostic_success(self, msg):
        self.browser_runtime_checked = True
        self.log(f"✅ {msg}")
        
        # 按钮变绿
        if hasattr(self, 'selenium_env_btn'):
            self.selenium_env_btn.config(
                text="✅ 浏览器启动已验证",
                fg="green", 
                bg="#f0fdf4",
                state=tk.NORMAL
            )
        
        # 自动启用
        previous = self.use_selenium_var.get()
        self.use_selenium_var.set(True)
        if not self._save_config():
            self.use_selenium_var.set(previous)
            self.log("❌ 浏览器模式配置未保存，已恢复原选择")
            return
        self.log("✅ 已自动勾选'启用浏览器模式'")

    def _on_diagnostic_fail(self, error_msg):
        self.browser_runtime_checked = False
        self.log(f"❌ 环境配置失败: {error_msg}")
        
        # 按钮变红
        if hasattr(self, 'selenium_env_btn'):
            self.selenium_env_btn.config(
                text="❌ 安装失败 (点击重试)", 
                fg="red", 
                bg="#fef2f2",
                state=tk.NORMAL
            )
            
        # 只有确认缺少系统 Chrome 时才提供下载页；是否打开由用户明确选择。
        browser = self.application.browser_status()
        if not browser['system_chrome_installed']:
            self._offer_chrome_download(browser['message'])
        else:
            messagebox.showerror(
                "浏览器测试失败",
                f"系统 Chrome 或驱动未通过实际启动测试。\n\n{error_msg[:300]}\n\n"
                "普通采集不受影响；可关闭浏览器模式后继续。",
                parent=self.root,
            )
    
    def _on_install_success(self):
        """安装成功回调"""
        self.log("✅ Selenium 安装成功！")
        self.selenium_available = True
        
        # 更新状态
        self._update_selenium_status()
        
        # 隐藏安装按钮
        if hasattr(self, 'selenium_install_btn'):
            self.selenium_install_btn.pack_forget()
        
        # 自动启用 Selenium
        previous = self.use_selenium_var.get()
        self.use_selenium_var.set(True)
        if not self._save_config():
            self.use_selenium_var.set(previous)
            messagebox.showwarning(
                "配置未保存", "环境安装已成功，但浏览器模式未保存，已恢复原选择。", parent=self.root)
            return
        
        messagebox.showinfo(
            "安装成功", 
            "Selenium 已安装成功！\n\n"
            "浏览器模式已自动启用，现在可以使用了。"
        )
    
    def _on_install_failed(self, error_msg: str):
        """安装失败回调"""
        self.log(f"❌ Selenium 安装失败: {error_msg}")
        
        # 恢复按钮状态
        if hasattr(self, 'selenium_install_btn'):
            self.selenium_install_btn.config(state=tk.NORMAL, text="📦 一键安装")
        
        self._update_selenium_status()
        
        messagebox.showerror(
            "安装失败", 
            f"Selenium 安装失败！\n\n"
            f"错误信息: {error_msg[:200]}\n\n"
            f"请尝试手动安装：\n"
            f"1. 打开命令提示符 (Win+R 输入 cmd)\n"
            f"2. 运行: pip install selenium webdriver-manager"
        )
    
    def _open_log_window(self):
        """打开独立日志窗口"""
        if self.log_window is not None and self.log_window.winfo_exists():
            self.log_window.lift()
            return
        
        self.log_window = tk.Toplevel(self.root)
        self.log_window.title("📋 实时日志 - BidMonitor")
        self.log_window.geometry("900x600")
        self.log_window.configure(bg=self.colors['bg'])
        
        # 添加图标
        try:
            self.log_window.iconbitmap(self.root.iconbitmap())
        except:
            pass
        
        # 工具栏
        toolbar = tk.Frame(self.log_window, bg=self.colors['card'], pady=5)
        toolbar.pack(fill=tk.X, padx=10, pady=5)
        
        tk.Button(
            toolbar, text="🗑️ 清除日志", command=self._clear_log,
            font=("Microsoft YaHei", 9),
            bg="#6b7280", fg="white", relief=tk.FLAT, padx=10, pady=3
        ).pack(side=tk.LEFT, padx=5)
        
        tk.Label(toolbar, text="日志实时同步中...", 
                 bg=self.colors['card'], fg="#22c55e",
                 font=("Microsoft YaHei", 9)).pack(side=tk.RIGHT, padx=10)
        
        # 日志文本区
        self.log_window_text = scrolledtext.ScrolledText(
            self.log_window, font=("Consolas", 11),
            bg=self.colors['light'], fg=self.colors['text'],
            insertbackground=self.colors['accent'],
            selectbackground=self.colors['accent']
        )
        self.log_window_text.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        
        # 复制现有日志到新窗口
        current_log = self.log_text.get("1.0", tk.END)
        self.log_window_text.insert("1.0", current_log)
        self.log_window_text.see(tk.END)
        
        # 关闭时清理引用
        def on_close():
            self.log_window_text = None
            self.log_window.destroy()
            self.log_window = None
        
        self.log_window.protocol("WM_DELETE_WINDOW", on_close)
    
    def _clear_log(self):
        """清除日志"""
        self.log_text.delete("1.0", tk.END)
        if self.log_window_text is not None:
            try:
                self.log_window_text.delete("1.0", tk.END)
            except:
                pass
        self.log("📝 日志已清除")
    
    def _refresh_notification_channel_status(self):
        """界面支持声明只来自桌面 Module，不自行推断真实可用性。"""
        if not hasattr(self, "notification_channel_status_var"):
            return
        try:
            status = self.application.notification_channels()
        except Exception as error:
            safe = self.application.redact_sensitive(str(error))
            self.notification_channel_status_var.set(f"渠道验证状态读取失败：{safe}")
            return
        release_labels = {"verified": "已验证", "unverified": "未验证", "disabled": "禁用"}
        lines = [status["summary"]]
        for channel in status["channels"]:
            lines.append(
                f"{channel['label']}：{release_labels[channel['release_state']]} / "
                f"{channel['enabled_label']}；{channel['support_statement']}"
            )
        self.notification_channel_status_var.set("\n".join(lines))

    def _update_notify_status(self):
        """更新通知配置状态显示"""
        # 邮箱状态
        if hasattr(self, 'email_status'):
            if self.email_configs:
                self.email_status.config(text=f"已配置 {len(self.email_configs)} 个邮箱 ✓", foreground="green")
                # 显示详情
                details = []
                for cfg in self.email_configs[:3]:
                    details.append(f"→ {cfg.get('receiver', '未知')}")
                if len(self.email_configs) > 3:
                    details.append(f"...还有 {len(self.email_configs) - 3} 个")
                if hasattr(self, 'email_detail'):
                    self.email_detail.config(text="  ".join(details))
            else:
                self.email_status.config(text="未配置", foreground="gray")
                if hasattr(self, 'email_detail'):
                    self.email_detail.config(text="")
        
        # 短信状态
        if hasattr(self, 'sms_status'):
            phone_list = self.sms_config.get('phone_list', [])
            if phone_list:
                self.sms_status.config(text=f"已配置 {len(phone_list)} 个号码 ✓", foreground="green")
                # 显示详情
                phones = ", ".join(phone_list[:3])
                if len(phone_list) > 3:
                    phones += f" ...等{len(phone_list)}个"
                sign = self.sms_config.get('sign_name', '')
                detail = f"签名: {sign}  |  号码: {phones}"
                if hasattr(self, 'sms_detail'):
                    self.sms_detail.config(text=detail)
            else:
                self.sms_status.config(text="未配置", foreground="gray")
                if hasattr(self, 'sms_detail'):
                    self.sms_detail.config(text="")
        
        # 微信状态
        if hasattr(self, 'wechat_status'):
            if self.wechat_config and (self.wechat_config.get('token') or self.wechat_config.get('webhook_url')):
                self.wechat_status.config(text="已配置 ✓", foreground="green")
                provider = self.wechat_config.get('provider', 'pushplus')
                has_token = bool(self.wechat_config.get('token'))
                detail = f"推送服务: {provider}  |  " + (
                    "Token: 已遮蔽" if has_token else "Webhook: 已配置（已遮蔽）")
                if hasattr(self, 'wechat_detail'):
                    self.wechat_detail.config(text=detail)
            else:
                self.wechat_status.config(text="未配置", foreground="gray")
                if hasattr(self, 'wechat_detail'):
                    self.wechat_detail.config(text="")
        
        # 语音状态
        if hasattr(self, 'voice_status'):
            phone_list = self.voice_config.get('phone_list', [])
            if phone_list and self.voice_config.get('tts_code'):
                self.voice_status.config(text=f"已配置 {len(phone_list)} 个号码 ✓", foreground="green")
                phones = ", ".join(phone_list[:3])
                if len(phone_list) > 3:
                    phones += f" ...等{len(phone_list)}个"
                if hasattr(self, 'voice_detail'):
                    self.voice_detail.config(text=f"呼叫号码: {phones}")
            else:
                self.voice_status.config(text="未配置", foreground="gray")
                if hasattr(self, 'voice_detail'):
                    self.voice_detail.config(text="")

    def _load_config(self):
        if self.CONFIG_FILE.exists():
            try:
                config = self.application.load_config()
                self.keywords_var.set(config.get('keywords', self.DEFAULT_KEYWORDS))
                self.exclude_var.set(config.get('exclude', self.DEFAULT_EXCLUDE))
                self.must_contain_var.set(config.get('must_contain', self.DEFAULT_MUST_CONTAIN))
                self.interval_var.set(str(config.get('interval', self.DEFAULT_INTERVAL)))
                self.email_configs = config.get('email_configs', self.email_configs)
                self.sms_config = config.get('sms_config', self.sms_config)
                self.wechat_config = config.get('wechat_config', self.wechat_config)
                self.voice_config = config.get('voice_config', self.voice_config)
                # 默认启用所有内置网站
                from apps.desktop.bidmonitor_desktop.monitor_core import get_default_sites
                all_site_keys = list(get_default_sites().keys())
                self.enabled_sites = config.get('enabled_sites', all_site_keys)
                self.custom_sites = config.get('custom_sites', [])
                # 加载联系人列表
                self.contacts = config.get('contacts', self.contacts)
                # 加载 AI 配置
                if 'ai' in config:
                    if hasattr(self, 'ai_enable_var'):
                        self.ai_enable_var.set(config['ai'].get('enable', False))
                    if hasattr(self, 'ai_url_var'):
                        self.ai_url_var.set(config['ai'].get('base_url', ''))
                    if hasattr(self, 'ai_key_var'):
                        self.ai_key_var.set(config['ai'].get('api_key', ''))
                    if hasattr(self, 'ai_model_var'):
                        self.ai_model_var.set(config['ai'].get('model', ''))
                        self.ai_model_combo.config(values=[self.ai_model_var.get()] if self.ai_model_var.get() else [])
                        self.ai_status_var.set('已加载保存的模型；可重新获取列表并测试。' if self.ai_model_var.get() else '填写完整端点和 Key 后获取模型，再选择模型测试。')
                    if hasattr(self, 'ai_prompt_text'):
                        disclosure = self.application.ai_disclosure(config)
                        self.ai_prompt_text.delete('1.0', tk.END)
                        self.ai_prompt_text.insert('1.0', disclosure['criteria'])
                        if disclosure['criteria_source'] == 'legacy_implicit':
                            self.ai_status_var.set('已显式展开旧版隐式行业标准；用户确认前不会执行 AI。')
                # 加载Selenium设置（只有在Selenium可用时才根据配置启用）
                if hasattr(self, 'use_selenium_var'):
                    saved_selenium = config.get('use_selenium', True)
                    # 只有 Selenium 可用时才使用保存的设置
                    if self._check_selenium_available()['status']:
                        self.use_selenium_var.set(saved_selenium)
                    else:
                        self.use_selenium_var.set(False)
                    # 更新状态显示
                    self._update_selenium_status()
                # 加载通知启用状态
                if hasattr(self, 'email_enabled'):
                    self.email_enabled.set(config.get('email_enabled', False))
                if hasattr(self, 'sms_enabled'):
                    self.sms_enabled.set(config.get('sms_enabled', False))
                if hasattr(self, 'wechat_enabled'):
                    self.wechat_enabled.set(config.get('wechat_enabled', False))
                if hasattr(self, 'voice_enabled'):
                    self.voice_enabled.set(config.get('voice_enabled', False))
                # 更新通知状态
                self._update_notify_status()
                # 更新联系人列表
                if hasattr(self, 'contact_listbox'):
                    self._update_contact_listbox()
                self.log("已加载上次的配置")
            except Exception as e:
                self.log(f"加载配置失败: {e}")
    
    def _save_config(self, ai_update=False):
        try:
            lifecycle = self.application.lifecycle_status()
            # 从完整有效配置开始，只覆盖用户实际可见的控件；未展示的旧字段和秘密不视为删除。
            config = self.application.load_config()
            config.update({
                'keywords': self.keywords_var.get(),
                'exclude': self.exclude_var.get(),
                'must_contain': self.must_contain_var.get(),
                'interval': int(self.interval_var.get() or self.DEFAULT_INTERVAL),
                'email_configs': self.email_configs,
                'sms_config': self.sms_config,
                'wechat_config': self.wechat_config,
                'voice_config': self.voice_config,
                'close_action': lifecycle['close_action'],
                'remember_close_action': lifecycle['close_action_remembered'],
                'enabled_sites': self.enabled_sites,
                'custom_sites': self.custom_sites,
                'email_enabled': self.email_enabled.get() if hasattr(self, 'email_enabled') else False,
                'sms_enabled': self.sms_enabled.get() if hasattr(self, 'sms_enabled') else False,
                'wechat_enabled': self.wechat_enabled.get() if hasattr(self, 'wechat_enabled') else False,
                'voice_enabled': self.voice_enabled.get() if hasattr(self, 'voice_enabled') else False,
                'contacts': self.contacts,
                'use_selenium': self.use_selenium_var.get() if hasattr(self, 'use_selenium_var') else False,
                'theme': self.theme_config,
                'ai': {
                    'enable': self.ai_enable_var.get() if hasattr(self, 'ai_enable_var') else False,
                    'base_url': self.ai_url_var.get() if hasattr(self, 'ai_url_var') else '',
                    'api_key': self.ai_key_var.get() if hasattr(self, 'ai_key_var') else '',
                    'model': self.ai_model_var.get().strip() if hasattr(self, 'ai_model_var') else '',
                    'prompt': self.ai_prompt_text.get('1.0', 'end-1c') if hasattr(self, 'ai_prompt_text') else '',
                },
            })
            ai_consent = False
            if ai_update:
                disclosure = self.application.ai_disclosure(config)
                if disclosure['confirmation_required']:
                    dialog = AITransparencyDialog(self.root, disclosure)
                    if not dialog.show():
                        self.ai_status_var.set('已取消启用；AI 配置未保存，未创建 AI 请求。')
                        return False
                    ai_consent = True
            self.application.save_config(
                config, ai_consent=ai_consent, preserve_ai=not ai_update)
        except Exception as e:
            safe_error = self.application.redact_sensitive(str(e))
            self.log(f"保存配置失败: {safe_error}")
            messagebox.showerror("配置未保存", safe_error, parent=self.root)
            return False
        self._refresh_notification_channel_status()
        return True

    def _save_ai_config(self):
        if self._save_config(ai_update=True):
            self.ai_status_var.set("AI 配置已保存；API Key 由当前用户凭据存储保护。")
            self.log("AI 配置已通过桌面 Module 安全保存")

    def _invalidate_ai_models(self, *args):
        self.ai_model_combo.config(values=[])
        self.ai_model_var.set('')
        self.ai_status_var.set('配置已修改，请重新获取模型并测试。')

    def _on_ai_url_changed(self, event=None):
        self._invalidate_ai_models()

    def _fetch_ai_models(self):
        self._run_ai_api_action('models')

    def _test_ai_connection(self):
        self._run_ai_api_action('test')

    def _run_ai_api_action(self, action):
        if self._ai_api_busy:
            return
        ai_config = {
            'enable': self.ai_enable_var.get(),
            'base_url': self.ai_url_var.get().strip(),
            'api_key': self.ai_key_var.get().strip(),
            'model': self.ai_model_var.get().strip(),
            'prompt': self.ai_prompt_text.get('1.0', 'end-1c'),
        }
        module_config = {'ai': ai_config}
        url, key, model = (
            ai_config['base_url'], ai_config['api_key'], ai_config['model'])
        try:
            from .ai_api import ApiError, chat_endpoint
            chat_endpoint(url)
            if not key:
                raise ApiError('请先填写 API Key。')
            if action == 'test' and not model:
                raise ApiError('请先获取模型并从下拉列表选择。')
        except ValueError as exc:
            self.ai_status_var.set(str(exc))
            return
        if action == 'test':
            disclosure = self.application.ai_model_test_disclosure(module_config)
            title, confirm_text = '模型简短请求与费用确认', '确认并发送简短测试'
        else:
            disclosure = self.application.ai_model_list_disclosure(module_config)
            title, confirm_text = '模型列表请求与 Key 外发确认', '确认并获取模型列表'
        dialog = AITransparencyDialog(
            self.root, disclosure, title=title, confirm_text=confirm_text)
        if not dialog.show():
            self.ai_status_var.set('已取消模型接口操作；未创建请求，也未启用正式 AI 筛选。')
            return
        self._ai_api_busy = True
        self.ai_models_btn.config(state=tk.DISABLED)
        self.ai_test_btn.config(state=tk.DISABLED)
        self.ai_status_var.set(
            '正在获取接口返回的模型列表...' if action == 'models'
            else '正在调用所选模型进行一次已确认的简短测试...')

        def finish(result, error):
            self._ai_api_busy = False
            self.ai_models_btn.config(state=tk.NORMAL)
            self.ai_test_btn.config(state=tk.NORMAL)
            if ((url, key) != (self.ai_url_var.get().strip(), self.ai_key_var.get().strip())
                    or (action == 'test' and model != self.ai_model_var.get().strip())):
                self.ai_status_var.set('配置已修改，已忽略旧检测结果，请重新检测。')
                return
            if error:
                self.ai_status_var.set(error)
            elif action == 'models':
                self.ai_model_combo.config(values=result)
                self.ai_model_var.set(model if model in result else result[0])
                self.ai_status_var.set(f'已获取 {len(result)} 个模型，请选择后测试可用性。')
            else:
                self.ai_status_var.set(result['message'])

        def worker():
            try:
                result = (
                    self.application.list_ai_models(module_config, consent=True) if action == 'models'
                    else self.application.test_ai_model(module_config, consent=True)
                )
                error = None
            except ApiError as exc:
                result, error = None, str(exc)
            except Exception:
                result, error = None, '检测失败，服务响应异常；请核对地址和接口兼容性。'
            self._post_to_ui(finish, result, error)
        threading.Thread(target=worker, daemon=True).start()

    def _validate_input(self) -> bool:
        if hasattr(self, 'ai_enable_var') and self.ai_enable_var.get():
            if not all(v.get().strip() for v in (self.ai_url_var, self.ai_key_var, self.ai_model_var)):
                messagebox.showwarning('AI配置未完成', '请填写 API URL、API Key，并获取和选择模型后再启用 AI。')
                return False
        try:
            interval = int(self.interval_var.get())
            if not 1 <= interval <= 10080:
                raise ValueError()
        except (ValueError, TypeError):
            messagebox.showwarning("提示", "监控间隔请输入 1～10080 之间的整数（分钟）")
            return False
        # 配置在启动时读取，运行中修改需停止后重新启动。
        # 检查是否至少配置了一种通知方式 (通过联系人)
        has_notification = False
        for contact in self.contacts:
            if not contact.get('enabled', True):
                continue
            # 检查邮件
            email = contact.get('email') or {}
            address = email if isinstance(email, str) else email.get('address')
            if self.email_enabled.get() and address:
                has_notification = True
                break
            # 检查短信
            if self.sms_enabled.get() and contact.get('phone'):
                has_notification = True
                break
            if self.voice_enabled.get() and contact.get('phone'):
                has_notification = True
                break
            # 检查微信
            if self.wechat_enabled.get() and contact.get('wechat_token'):
                has_notification = True
                break
        
        if not has_notification:
            messagebox.showwarning("提示", "建议至少配置一个联系人的通知方式（邮箱/短信/微信）")
        return True
    
    def _capture_run_config(self):
        """以完整有效配置为基线，冻结普通 UI 设置和 Module 中实际保存的 AI 配置。"""
        config = self.application.load_config()
        persisted_ai = copy.deepcopy(config.get('ai', {'enable': False}))
        config.update({
            'keywords': self.keywords_var.get() or self.DEFAULT_KEYWORDS,
            'exclude': self.exclude_var.get(),
            'must_contain': self.must_contain_var.get(),
            'interval': int(self.interval_var.get()),
            'enabled_sites': self.enabled_sites,
            'custom_sites': self.custom_sites,
            'use_selenium': self.use_selenium_var.get(),
            'ai': persisted_ai,
            'contacts': self.contacts,
            'email_enabled': self.email_enabled.get(),
            'sms_enabled': self.sms_enabled.get(),
            'wechat_enabled': self.wechat_enabled.get(),
            'voice_enabled': self.voice_enabled.get(),
            'sms_config': self.sms_config,
            'wechat_config': self.wechat_config,
            'voice_config': self.voice_config,
        })
        self.run_config = self.application.snapshot(config)
        self.log("本次使用启动时的配置；修改规则、来源或通知设置后，请停止并重新启动。")

    def _finish_monitor(self):
        self.once_btn.config(state=tk.NORMAL)
        self.start_btn.config(state=tk.NORMAL)
        self.stop_btn.config(state=tk.DISABLED)
        if self._stop_requested:
            self.status_var.set("已停止")

    def _post_to_ui(self, callback, *args):
        """工作线程只写队列；Tk createcommand/after 只能由主线程执行。"""
        if not self._closing:
            self.ui_queue.put((callback, args))

    def _prepare_ai_for_run_start(self):
        """Persist the checkbox's AI switch at run start without bypassing #9 consent.

        Ordinary non-run saves keep preserve_ai=True so unrelated saves never toggle AI.
        """
        if not hasattr(self, 'ai_enable_var'):
            return True
        try:
            persisted_ai = self.application.load_config().get('ai')
            if not self.ai_enable_var.get():
                if not persisted_ai or persisted_ai.get('enable', False) is not True:
                    return True
                merged_ai = copy.deepcopy(persisted_ai)
                merged_ai['enable'] = False
                config = self.application.load_config()
                config['ai'] = merged_ai
                self.application.save_config(
                    config, ai_consent=False, preserve_ai=False)
                return True
            if persisted_ai and persisted_ai.get('enable') is True:
                return True
        except Exception as error:
            safe_error = self.application.redact_sensitive(str(error))
            self.log(f"保存 AI 启用状态失败: {safe_error}")
            messagebox.showerror("AI 配置未保存", safe_error, parent=self.root)
            return False
        if self._save_config(ai_update=True):
            return True
        self.ai_enable_var.set(False)
        return False

    def _start_monitor(self):
        if self.application.lifecycle_status()["busy"]:
            return
        if not self._validate_input():
            return
        if not self._prepare_ai_for_run_start():
            return
        if not self._save_config():
            return
        self._capture_run_config()
        configuration_error = self.application.validate_run(self.run_config)
        if configuration_error:
            self._refresh_source_status()
            self._show_run_configuration_error(configuration_error['source_error'])
            self.queue_log(f"检索未执行：{configuration_error['source_error']}")
            return
        self._stop_requested = False
        self.start_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        self.once_btn.config(state=tk.DISABLED)
        self.log("开始监控...")
        self.status_var.set("监控中...")
        try:
            self.application.start_monitoring(
                self.run_config,
                progress_callback=self._report_progress,
                log_callback=self.queue_log,
                result_callback=self._handle_run_result,
                finished_callback=self._monitor_finished,
            )
        except Exception as error:
            self._finish_monitor()
            messagebox.showerror("监控未启动", str(error), parent=self.root)

    def _monitor_finished(self):
        self._post_to_ui(self._finish_monitor)

    def _stop_monitor(self):
        self._stop_requested = True
        self.application.stop()
        self.start_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.DISABLED)
        self.once_btn.config(state=tk.DISABLED)
        self.log("⏹️ 用户已手动停止检索/监控")
        self.status_var.set("正在停止，等待当前请求结束...")

    def _crawl_once(self):
        if self.application.lifecycle_status()["busy"]:
            return
        if not self._validate_input():
            return
        if not self._prepare_ai_for_run_start():
            return
        if not self._save_config():
            return
        self._capture_run_config()
        configuration_error = self.application.validate_run(self.run_config)
        if configuration_error:
            self._refresh_source_status()
            self._show_run_configuration_error(configuration_error['source_error'])
            self.queue_log(f"检索未执行：{configuration_error['source_error']}")
            return
        self._stop_requested = False
        self.once_btn.config(state=tk.DISABLED)
        self.start_btn.config(state=tk.DISABLED)
        self.stop_btn.config(state=tk.NORMAL)
        self.log("开始立即检索...")
        self.status_var.set("🔄 正在准备采集...")
        try:
            self.application.start_single_run(
                self.run_config,
                progress_callback=self._report_progress,
                log_callback=self.queue_log,
                result_callback=self._handle_run_result,
                finished_callback=self._monitor_finished,
            )
        except Exception as error:
            self._finish_monitor()
            messagebox.showerror("检索未启动", str(error), parent=self.root)


    def _clear_history(self):
        """清除历史数据"""
        if self.application.lifecycle_status()["busy"]:
            messagebox.showinfo("提示", "请先停止检索，等待当前任务结束后再清空历史。")
            return
        if messagebox.askyesno("确认", "确定要清除所有历史数据吗？\n清除后，下次检索将重新抓取所有信息并发送通知。"):
            try:
                self.application.clear_history()
                self.log("历史数据已清除")
                messagebox.showinfo("成功", "历史数据已清除！\n请点击'立即检索'重新抓取。")
            except Exception as e:
                self.log(f"清除失败: {e}")
                messagebox.showerror("错误", f"清除失败: {e}")

    def _report_progress(self, current, total, site_name):
        self._post_to_ui(
            lambda c=current, t=total, n=site_name: self.status_var.set(
                f"🔍 正在检索 ({c}/{t}) - {n}"))

    def _handle_run_result(self, result):
        """单次与持续监控共用同一 Module 结果的界面呈现。"""
        if self._closing:
            return
        new_count = result.get('new_count', 0)
        self._post_to_ui(self._refresh_source_status)
        if result.get('source_error'):
            self.queue_log(f"检索未执行：{result['source_error']}")
            if result.get('error_code') in ('NO_VALID_SOURCES', 'BROWSER_UNAVAILABLE'):
                self._post_to_ui(self._show_run_configuration_error, result['source_error'])
            elif result.get('error_code') == 'RUN_RUNTIME_ERROR':
                self._post_to_ui(lambda: self.status_var.set(
                    "❌ 检索失败，请查看实时日志；修正后可直接重新检索"))
            elif result.get('error_code') == 'MONITOR_RUNTIME_ERROR':
                self._post_to_ui(lambda: self.status_var.set(
                    "❌ 监控异常结束；请查看实时日志，修正后可直接重试"))
            else:
                self._post_to_ui(lambda: self.status_var.set(
                    "来源加载失败：请查看网站源状态；修正后可直接重试"))
            return
        if result.get('stopped'):
            self.queue_log(f"检索已停止，已保存 {new_count} 条新信息，待下次运行通知")
            return
        self.queue_log(f"检索完成，发现 {new_count} 条新信息")
        if result.get('failed_sites'):
            self._post_to_ui(lambda: self.status_var.set(
                f"⚠️ 来源失败或部分采集 | 发现 {new_count} 条新信息；请查看网站源状态"
            ))
        else:
            self._post_to_ui(lambda: self.status_var.set(
                f"最后检索: {datetime.now().strftime('%H:%M')} | 发现 {new_count} 条新信息"
            ))
        if self.application.lifecycle_status()["state"] == "monitoring":
            interval = self.run_config.interval * 60
            self._post_to_ui(
                self._countdown_to_next, interval,
                datetime.now() + timedelta(seconds=interval),
            )

    def _countdown_to_next(self, remaining, next_time):
        """仅呈现 Module 的等待状态；是否运行始终由 Interface 判定。"""
        if (self._closing or self._stop_requested or
                self.application.lifecycle_status()["state"] != "monitoring"):
            return
        minutes, seconds = divmod(max(0, remaining), 60)
        next_str = next_time.strftime("%H:%M:%S")
        self.status_var.set(f"⏳ 下次检索: {next_str} (剩余 {minutes}分{seconds}秒)")
        self._countdown_after = self.root.after(
            1000, lambda: self._countdown_to_next(remaining - 1, next_time))

    def _on_close(self):
        """把关闭决策交给 Module；仅在后端真实启动后隐藏窗口。"""
        if self._closing:
            return
        result = self.application.request_close(tray_adapter=self.tray)
        if result["action"] == "ask":
            choice = CloseDialog(self.root).show()
            if choice is None:
                return
            result = self.application.request_close(
                choice["action"], remember=choice["remember"], tray_adapter=self.tray)
        self._apply_close_result(result)

    def _apply_close_result(self, result):
        if result.get("warning"):
            self.log(f"⚠️ {result['warning']}")
        if result["action"] == "exit":
            self._quit_app(close_result=result)
            return
        if result["action"] == "background":
            try:
                self.root.withdraw()
            except Exception as error:
                self.tray.stop()
                result = {
                    "action": "error", "error_code": "WINDOW_HIDE_FAILED",
                    "message": f"窗口无法隐藏，已停止托盘并保持监控窗口：{error}",
                }
            else:
                self._background = True
                self.status_var.set("后台运行；可通过系统托盘显示窗口或退出")
                self.tray.update_title("招标监控 · 后台运行")
                self._tray_watch_after = self.root.after(500, self._watch_tray)
                self.log("程序已进入真实系统托盘后台；停止和退出仍可通过托盘操作")
                self.lifecycle_message_var.set("")
                if result.get("warning"):
                    messagebox.showwarning("关闭选择未记住", result["warning"], parent=self.root)
                return
        if result.get("error_code"):
            self._background = False
            self.root.deiconify()
            self.status_var.set("窗口保持打开；未转入后台")
            self.lifecycle_message_var.set(result["message"])
            self.log(f"❌ {result['message']}")
            messagebox.showerror("无法转到系统托盘", result["message"], parent=self.root)

    def _watch_tray(self):
        """后台期持续核验后端；消失时恢复可见窗口，绝不保留假后台。"""
        if (self._closing or not self._background or
                getattr(self.tray, "stopping", False)):
            return
        if not getattr(self.tray, "running", False):
            self._background = False
            self.root.deiconify()
            self.root.lift()
            busy = self.application.lifecycle_status()["busy"]
            message = "系统托盘后端已停止，窗口已恢复；不再显示为后台运行。"
            self.status_var.set("监控中；托盘不可用，窗口已恢复" if busy else "已就绪；托盘已退出")
            self.lifecycle_message_var.set(message)
            self.log(f"❌ {message}")
            messagebox.showerror("系统托盘已不可用", message, parent=self.root)
            return
        self._tray_watch_after = self.root.after(1000, self._watch_tray)

    def _show_window(self):
        """托盘“显示窗口”：保留监控状态，不将显示当成停止。"""
        if self._closing:
            return
        self._background = False
        callback = getattr(self, "_tray_watch_after", None)
        if callback is not None:
            try:
                self.root.after_cancel(callback)
            except (tk.TclError, RuntimeError):
                pass
        self.tray.stop()
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        busy = self.application.lifecycle_status()["busy"]
        self.status_var.set("监控中..." if busy else "已就绪")
        self._sync_autostart_from_system()
        self._update_close_preference()

    def _quit_app(self, close_result=None):
        """真正退出：经 Module 停止任务，再停止托盘并销毁主循环。"""
        if self._closing:
            return
        self._closing = True
        if close_result is None:
            close_result = self.application.request_close("exit", tray_adapter=self.tray)
        self._stop_requested = True
        if self.tray:
            self.tray.stop()
        for name in ("_clock_after", "_queue_after", "_tray_watch_after", "_countdown_after"):
            callback = getattr(self, name, None)
            if callback is not None:
                try:
                    self.root.after_cancel(callback)
                except (tk.TclError, RuntimeError):
                    pass
        # 正常关闭、恢复后重启和彻底删除共用同一生命周期与日志释放路径。
        self._close_data_file_logs()
        self.root.destroy()

    def run(self):
        self.root.mainloop()
        return 0


def main(application=None):
    app = MonitorGUI(application=application)
    app.run()


if __name__ == '__main__':
    main()
