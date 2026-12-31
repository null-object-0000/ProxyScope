package main

import (
	"errors"
	"fmt"
	"maps"
	"os/exec"
	"slices"
	"time"
)

type Patrol struct {
	last       M
	key        [3]string
	bad        int
	due, until time.Time
}

func (a *App) patrol() {
	var state Patrol
	for a.ctx.Err() == nil {
		p, e := policy(a.health)
		if e == nil {
			if !maps.Equal(p.Settings, state.last) {
				state.last = p.Settings
				state.bad = 0
				state.due = time.Time{}
			}
			if p.Settings["enabled"] == true && time.Now().After(state.due) && a.speed.TryLock() {
				state.due = time.Now().Add(time.Duration(num(p.Settings["interval"])) * time.Minute)
				e = a.check(&state, p.Settings)
				a.speed.Unlock()
			}
		}
		if e != nil {
			state.bad = 0
			state.due = time.Now().Add(5 * time.Minute)
			a.event("巡检暂停 · " + e.Error())
		}
		pause(a.ctx, 10*time.Second)
	}
}
func (a *App) check(state *Patrol, p M) error {
	c, e := flClient()
	if e != nil {
		return e
	}
	rt, e := c.routing()
	if e != nil {
		return e
	}
	role := str(p["role"])
	g := rt.target(role)
	leaf := rt.Groups.leaf(g)
	if !rt.ready() || !rt.Groups.real(leaf) {
		return errors.New("无独立测速组或未命中分流规则")
	}
	key := [3]string{c.Profile, g, leaf}
	if key != state.key {
		state.bad = 0
		state.key = key
	}
	probe := rt.Groups[probeGroup]
	target := leaf
	if !slices.Contains(probe.All, leaf) {
		target = g
	}
	r, e := a.via(a.ctx, c, probeGroup, probe.Now, target, leaf, quick)
	if errors.Is(e, errBudget) || errors.Is(e, errRoute) || !c.same() || errors.Is(e, errRestore) {
		if e != nil {
			return e
		}
		return errRoute
	}
	a.observe(c.Profile, leaf, r["connect_ms"], e == nil)
	up := num(r["up_bps"]) / 1024
	if e != nil || up < num(p["minimum"]) {
		state.bad++
	} else {
		state.bad = 0
	}
	msg := fmt.Sprintf("巡检 %s · 上传 %.0f KiB/s · 连续异常 %d", leaf, up, state.bad)
	a.event(msg)
	if state.bad < int(num(p["consecutive"])) || time.Now().Before(state.until) {
		return nil
	}
	state.until = time.Now().Add(time.Duration(num(p["cooldown"])) * time.Minute)
	if p["notify"] == true {
		go exec.Command("notify-send", "ProxyScope 上传异常", msg).Run()
	}
	if p["failover"] == true {
		current, e := c.proxies()
		if e != nil || !c.same() || current.leaf(g) != leaf {
			return errRoute
		}
		opt, e := a.options(M{"role": role, "mode": "quick", "metric": "up", "budget": num(p["budget"]), "auto": true})
		if e != nil {
			return e
		}
		opt.guard = p
		a.compare(a.newJob(), opt)
	}
	return nil
}
