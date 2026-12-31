package main

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"syscall"
	"time"
)

func process(name string) *os.Process {
	target, e := filepath.EvalSymlinks(filepath.Join(env("FLCLASH_INSTALL_DIR", "/opt/FlClash"), name))
	if e != nil {
		return nil
	}
	entries, _ := os.ReadDir("/proc")
	for _, entry := range entries {
		pid, e := strconv.Atoi(entry.Name())
		if e != nil {
			continue
		}
		dir := filepath.Join("/proc", entry.Name())
		exe, e := os.Readlink(filepath.Join(dir, "exe"))
		if e != nil || exe != target {
			continue
		}
		info, e := os.Stat(dir)
		if e == nil && info.Sys().(*syscall.Stat_t).Uid == uint32(os.Getuid()) {
			p, _ := os.FindProcess(pid)
			return p
		}
	}
	return nil
}
func atomicWrite(path string, data []byte) error {
	tmp, e := os.CreateTemp(filepath.Dir(path), ".proxyscope-*")
	if e != nil {
		return e
	}
	defer os.Remove(tmp.Name())
	_, e = tmp.Write(data)
	if err := tmp.Close(); e == nil {
		e = err
	}
	if e != nil {
		return e
	}
	return os.Rename(tmp.Name(), path)
}
func writeProfile(pid string) error {
	if process("FlClash") != nil {
		return errors.New("FlClash 仍在运行")
	}
	// FlClash uses a POSIX record lock on Linux. Hold the same lock
	// through the atomic rename so a second app cannot overwrite our change.
	lock, e := os.OpenFile(filepath.Join(appDir, "FlClash.lock"), os.O_RDWR|os.O_CREATE, 0600)
	if e != nil {
		return e
	}
	defer lock.Close()
	if e = syscall.FcntlFlock(lock.Fd(), syscall.F_SETLK, &syscall.Flock_t{Type: syscall.F_WRLCK, Whence: 0}); e != nil {
		return errors.New("FlClash 配置仍被占用")
	}
	id, e := strconv.ParseInt(pid, 10, 64)
	if e != nil {
		return e
	}
	outer, conf, e := preferences()
	if e != nil {
		return e
	}
	props := map[string]json.RawMessage{}
	if b := conf["appSettingProps"]; b != nil {
		if json.Unmarshal(b, &props) != nil || props == nil {
			return errors.New("应用偏好无效")
		}
	}
	props["autoRun"] = json.RawMessage("true")
	conf["appSettingProps"], _ = json.Marshal(props)
	conf["currentProfileId"], _ = json.Marshal(id)
	inner, e := json.Marshal(conf)
	if e != nil {
		return e
	}
	outer["flutter.config"], _ = json.Marshal(string(inner))
	data, e := json.Marshal(outer)
	if e != nil {
		return e
	}
	path := filepath.Join(appDir, "shared_preferences.json")
	backup, e := os.ReadFile(path)
	if e != nil {
		return e
	}
	if e = atomicWrite(path+".flclashctl.bak", backup); e != nil {
		return e
	}
	return atomicWrite(path, data)
}
func selectProfile(pid string) (Client, error) {
	var c Client
	if _, ok := profiles()[pid]; !ok {
		return c, errors.New("订阅不存在")
	}
	if _, e := strconv.ParseInt(pid, 10, 64); e != nil {
		return c, e
	}
	if _, e := os.Stat(filepath.Join(appDir, "profiles", pid+".yaml")); e != nil {
		return c, e
	}
	path := filepath.Join(env("FLCLASH_INSTALL_DIR", "/opt/FlClash"), "FlClash")
	if _, e := exec.LookPath("systemd-run"); e != nil {
		return c, e
	}
	if e := exec.Command("systemctl", "--user", "show-environment").Run(); e != nil {
		return c, e
	}
	app := process("FlClash")
	if app == nil {
		return c, errors.New("FlClash 未运行")
	}
	if e := app.Signal(syscall.SIGTERM); e != nil {
		return c, e
	}
	for i := 0; i < 100 && (process("FlClash") != nil || process("FlClashCore") != nil); i++ {
		time.Sleep(200 * time.Millisecond)
	}
	if process("FlClash") != nil {
		return c, errors.New("FlClash 退出超时")
	}
	e := writeProfile(pid)
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	if err := exec.CommandContext(ctx, "systemd-run", "--user", "--quiet", "--collect", "--property=ExitType=cgroup", path).Run(); err != nil {
		cmd := exec.Command(path)
		cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
		if err = cmd.Start(); err != nil {
			return c, err
		}
		go cmd.Wait()
	}
	for i := 0; i < 65; i++ {
		time.Sleep(500 * time.Millisecond)
		now, err := flClient()
		if err == nil && process("FlClash") != nil && now.Profile == pid && now.get("/version", &M{}) == nil {
			return now, e
		}
	}
	return c, errors.New("FlClash 启动超时")
}
