"""Password-masked Windows-local owner setup. No HTTP server or secret files."""
import argparse
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import messagebox,ttk

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from local_config import load_config
from scripts.auth_admin import configure_local_owner_login,LocalLoginSetupError


class LoginSetupForm(ttk.Frame):
    def __init__(self, root, on_success, saver=configure_local_owner_login):
        super().__init__(root,padding=28)
        self.on_success=on_success;self.saver=saver
        self.login=tk.StringVar(root);self.password=tk.StringVar(root);self.confirmation=tk.StringVar(root)
        self.feedback=tk.StringVar(root)
        self.grid(sticky='nsew');self.columnconfigure(0,weight=1)
        ttk.Label(self,text='Set up your Postlane login',font=('Segoe UI',18,'bold')).grid(row=0,column=0,sticky='w',pady=(0,8))
        ttk.Label(self,text='For Postlane only — not your Gmail password.',wraplength=400).grid(row=1,column=0,sticky='w',pady=(0,20))
        ttk.Label(self,text='Login name').grid(row=2,column=0,sticky='w')
        self.login_entry=ttk.Entry(self,textvariable=self.login,width=42)
        self.login_entry.grid(row=3,column=0,sticky='ew',pady=(5,14))
        ttk.Label(self,text='Password').grid(row=4,column=0,sticky='w')
        self.password_entry=ttk.Entry(self,textvariable=self.password,show='●',width=42)
        self.password_entry.grid(row=5,column=0,sticky='ew',pady=(5,14))
        ttk.Label(self,text='Confirm password').grid(row=6,column=0,sticky='w')
        self.confirm_entry=ttk.Entry(self,textvariable=self.confirmation,show='●',width=42)
        self.confirm_entry.grid(row=7,column=0,sticky='ew',pady=(5,12))
        ttk.Label(self,textvariable=self.feedback,foreground='#a12e2e',wraplength=400).grid(row=8,column=0,sticky='w',pady=(0,12))
        self.save_button=ttk.Button(self,text='Save login',command=self.save)
        self.save_button.grid(row=9,column=0,sticky='ew')
        ttk.Label(self,text='Stored as a password hash. Never sent to chat.',wraplength=400).grid(row=10,column=0,sticky='w',pady=(16,0))
        self.login_entry.focus_set()
        root.bind('<Return>',lambda event:self.save())

    def save(self):
        if self.save_button.instate(['disabled']):return
        self.feedback.set('');self.save_button.state(['disabled']);self.update_idletasks()
        try:
            self.saver(self.login.get(),self.password.get(),self.confirmation.get())
        except LocalLoginSetupError as error:
            self.feedback.set(str(error))
        except Exception:
            self.feedback.set('Could not save the login. Check your local installation and try again.')
        else:
            self.password.set('');self.confirmation.set('')
            self.on_success()
        finally:
            if self.winfo_exists():self.save_button.state(['!disabled'])


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--data',required=True)
    args=parser.parse_args();data=Path(args.data).resolve()
    root=tk.Tk();root.withdraw();root.title('Postlane Login Setup')
    root.resizable(False,False)
    try:
        if (data/'postlane.ico').exists():root.iconbitmap(str(data/'postlane.ico'))
    except tk.TclError:pass
    root.report_callback_exception=lambda *unused:messagebox.showerror('Postlane','The form could not complete that action. No password was logged.',parent=root)
    try:
        settings=load_config(data)
        if not str(settings.get('LOCAL_COMPANY_ID','')).isdigit() or int(settings['LOCAL_COMPANY_ID'])<1:
            raise ValueError('Local workspace required')
    except Exception:
        messagebox.showerror('Postlane','Open this form from your Postlane installation Windows account. Its protected configuration must be available.',parent=root)
        root.destroy();return
    style=ttk.Style(root);style.theme_use('clam')
    style.configure('.',font=('Segoe UI',10))
    style.configure('TButton',padding=10)
    def complete():
        messagebox.showinfo('Postlane','Your login is ready. Sign in with the login name and password you chose. Previous sessions have been signed out.',parent=root)
        try:
            subprocess.Popen([sys.executable,str(ROOT/'local_control.py'),'open','--data',str(data)],cwd=ROOT,
                creationflags=subprocess.CREATE_NO_WINDOW,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except Exception:
            messagebox.showinfo('Postlane','Your login was saved. Open Postlane using its desktop icon.',parent=root)
        root.after_idle(root.destroy)
    LoginSetupForm(root,complete)
    root.update_idletasks()
    width=root.winfo_reqwidth();height=root.winfo_reqheight()
    root.geometry(f'{width}x{height}+{max(0,(root.winfo_screenwidth()-width)//2)}+{max(0,(root.winfo_screenheight()-height)//2)}')
    root.deiconify();root.lift();root.focus_force()
    root.mainloop()


if __name__=='__main__':main()
