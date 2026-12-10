#!/usr/bin/env python3
"""Deterministic 3D twisted-thread Blinn-Phong embroidery stitch renderer.

Generates individual 680x600 RGB panels for all 18 Ink/Stitch stitch types.
Used either directly (--mode procedural) or as deterministic fallback in
headless CI environments where native Ink/Stitch GTK/realistic preview is
unavailable.
"""

from __future__ import annotations

import math
import numpy as np
import cv2


class StitchCanvas:
    def __init__(self, width: int = 680, height: int = 600, bg_color=(255, 255, 255)):
        self.w = width
        self.h = height
        yy, xx = np.mgrid[0:height, 0:width]
        weave = (np.sin(xx * 1.5) * np.sin(yy * 1.5)) * 1.6
        self.img = np.zeros((height, width, 3), dtype=np.float32)
        for c in range(3):
            self.img[:, :, c] = np.clip(bg_color[c] - 1.5 + weave, 0, 255)
        self.stitches: list[tuple] = []

    def add_stitch(self, x0, y0, x1, y1, radius=4.0, rgb=(30, 64, 175), twist_freq=0.65, draw_holes=True):
        if math.hypot(x1 - x0, y1 - y0) < 0.8:
            return
        self.stitches.append(
            (float(x0), float(y0), float(x1), float(y1), float(radius), tuple(rgb), float(twist_freq), bool(draw_holes))
        )

    def add_polyline(self, pts, radius=4.0, rgb=(30, 64, 175), max_seg_len=None, twist_freq=0.65, draw_holes=True):
        if len(pts) < 2:
            return
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            dist = math.hypot(x1 - x0, y1 - y0)
            if max_seg_len is None or dist <= max_seg_len:
                self.add_stitch(x0, y0, x1, y1, radius, rgb, twist_freq, draw_holes)
            else:
                n = max(1, int(round(dist / max_seg_len)))
                for k in range(n):
                    t0, t1 = k / n, (k + 1) / n
                    self.add_stitch(
                        x0 + (x1 - x0) * t0,
                        y0 + (y1 - y0) * t0,
                        x0 + (x1 - x0) * t1,
                        y0 + (y1 - y0) * t1,
                        radius,
                        rgb,
                        twist_freq,
                        draw_holes,
                    )

    def render(self) -> np.ndarray:
        lx, ly, lz = -0.36, -0.46, 0.8115
        hx, hy, hz = lx, ly, lz + 1.0
        hn = math.sqrt(hx * hx + hy * hy + hz * hz)
        hx, hy, hz = hx / hn, hy / hn, hz / hn

        shadow_mask = np.zeros((self.h, self.w), dtype=np.float32)
        hole_mask = np.zeros((self.h, self.w), dtype=np.float32)
        for (x0, y0, x1, y1, r, _rgb, _tf, dh) in self.stitches:
            sx0, sy0 = int(round(x0 + r * 0.45)), int(round(y0 + r * 0.55))
            sx1, sy1 = int(round(x1 + r * 0.45)), int(round(y1 + r * 0.55))
            cv2.line(shadow_mask, (sx0, sy0), (sx1, sy1), 1.0, max(1, int(round(r * 1.9))), cv2.LINE_AA)
            if dh:
                hr = max(1, int(round(r * 0.52)))
                cv2.circle(hole_mask, (int(round(x0)), int(round(y0))), hr, 1.0, -1, cv2.LINE_AA)
                cv2.circle(hole_mask, (int(round(x1)), int(round(y1))), hr, 1.0, -1, cv2.LINE_AA)

        shadow_blur = cv2.GaussianBlur(shadow_mask, (0, 0), sigmaX=2.6, sigmaY=2.6)
        hole_blur = cv2.GaussianBlur(hole_mask, (0, 0), sigmaX=0.9, sigmaY=0.9)
        darken = (1.0 - 0.16 * np.clip(shadow_blur, 0, 1)) * (1.0 - 0.19 * np.clip(hole_blur, 0, 1))
        self.img *= darken[:, :, None]

        out = self.img
        h_img, w_img = self.h, self.w

        for (x0, y0, x1, y1, r, rgb, tf, _dh) in self.stitches:
            dx, dy = x1 - x0, y1 - y0
            seg_len = math.hypot(dx, dy)
            if seg_len < 0.8:
                continue
            ux, uy = dx / seg_len, dy / seg_len
            vx, vy = -uy, ux

            pad = int(math.ceil(r + 2.0))
            xmin = max(0, int(math.floor(min(x0, x1))) - pad)
            xmax = min(w_img - 1, int(math.ceil(max(x0, x1))) + pad)
            ymin = max(0, int(math.floor(min(y0, y1))) - pad)
            ymax = min(h_img - 1, int(math.ceil(max(y0, y1))) + pad)
            if xmax < xmin or ymax < ymin:
                continue

            xs = np.arange(xmin, xmax + 1, dtype=np.float32)[None, :] - x0
            ys = np.arange(ymin, ymax + 1, dtype=np.float32)[:, None] - y0

            u = xs * ux + ys * uy
            w = xs * vx + ys * vy
            u_clamped = np.clip(u, 0.0, seg_len)
            du = u - u_clamped
            dist_axis = np.sqrt(du * du + w * w)

            dive = min(r * 1.05, seg_len * 0.30)
            end_dist = np.minimum(u, seg_len - u)
            taper = np.clip(end_dist / max(dive, 1e-3), 0.0, 1.0)
            r_eff = r * (0.66 + 0.34 * np.sqrt(taper))

            alpha = np.clip((r_eff - dist_axis) * 1.4 + 0.5, 0.0, 1.0)
            if not np.any(alpha > 0.01):
                continue

            sh_xs = xs - r * 0.22
            sh_ys = ys - r * 0.28
            sh_u = sh_xs * ux + sh_ys * uy
            sh_w = sh_xs * vx + sh_ys * vy
            sh_du = sh_u - np.clip(sh_u, 0.0, seg_len)
            sh_dist = np.sqrt(sh_du * sh_du + sh_w * sh_w)
            sh_alpha = np.clip((r * 1.15 - sh_dist) * 0.40, 0.0, 0.24) * (1.0 - alpha)

            v = np.clip(w / np.maximum(r_eff, 1e-3), -1.0, 1.0)
            dive_tilt = np.where(
                u < dive,
                -(1.0 - np.clip(u / dive, 0.0, 1.0)) * 0.65,
                np.where(u > seg_len - dive, (1.0 - np.clip((seg_len - u) / dive, 0.0, 1.0)) * 0.65, 0.0),
            )

            twist_phase = u * tf + v * 2.1
            twist_grad = np.cos(twist_phase) * 0.30
            twist_ao = 0.87 + 0.13 * np.sin(twist_phase)

            n_u = dive_tilt + twist_grad * 0.85
            n_v = v + twist_grad * 0.38
            n_z = np.sqrt(np.clip(1.0 - np.clip(v * v, 0.0, 0.96) - 0.25 * dive_tilt * dive_tilt, 0.08, 1.0))

            nx = n_u * ux + n_v * vx
            ny = n_u * uy + n_v * vy
            nz = n_z
            n_inv = 1.0 / np.sqrt(nx * nx + ny * ny + nz * nz + 1e-6)
            nx *= n_inv
            ny *= n_inv
            nz *= n_inv

            ndotl = np.clip(nx * lx + ny * ly + nz * lz, 0.0, 1.0)
            ndoth = np.clip(nx * hx + ny * hy + nz * hz, 0.0, 1.0)
            spec = np.power(ndoth, 18.0) * 0.60 * twist_ao
            end_ao = 0.72 + 0.28 * taper
            edge_ao = 0.76 + 0.24 * np.sqrt(np.clip(1.0 - v * v, 0.0, 1.0))
            diff = (0.30 + 0.82 * ndotl) * twist_ao * end_ao * edge_ao

            patch = out[ymin : ymax + 1, xmin : xmax + 1]
            if np.any(sh_alpha > 0.005):
                patch *= 1.0 - sh_alpha[:, :, None]

            tr = np.clip(rgb[0] * diff + 255.0 * spec, 0.0, 255.0)
            tg = np.clip(rgb[1] * diff + 255.0 * spec, 0.0, 255.0)
            tb = np.clip(rgb[2] * diff + 255.0 * spec, 0.0, 255.0)

            inv_a = 1.0 - alpha
            patch[:, :, 0] = patch[:, :, 0] * inv_a + tr * alpha
            patch[:, :, 1] = patch[:, :, 1] * inv_a + tg * alpha
            patch[:, :, 2] = patch[:, :, 2] * inv_a + tb * alpha

        return np.clip(out, 0, 255).astype(np.uint8)


def resample_polyline(pts, step: float):
    if len(pts) < 2:
        return pts
    out = [pts[0]]
    acc = 0.0
    for i in range(1, len(pts)):
        x0, y0 = pts[i - 1]
        x1, y1 = pts[i]
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg < 1e-6:
            continue
        cur = 0.0
        while acc + (seg - cur) >= step:
            need = step - acc
            t = (cur + need) / seg
            out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
            cur += need
            acc = 0.0
        acc += seg - cur
    if math.hypot(pts[-1][0] - out[-1][0], pts[-1][1] - out[-1][1]) > step * 0.35:
        out.append(pts[-1])
    return out


def add_tatami_fill(canvas, mask, angle_deg=45.0, row_spacing=5.2, stitch_len=28.0, staggers=4, radius=3.1, rgb=(30, 58, 138)):
    h, w = mask.shape
    cx, cy = w / 2.0, h / 2.0
    rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(rad), math.sin(rad)
    diag = math.hypot(w, h)
    for r_idx, v in enumerate(np.arange(-diag / 2.0, diag / 2.0, row_spacing)):
        us = np.arange(-diag / 2.0, diag / 2.0, 1.5)
        xs = cx + us * cos_a - v * sin_a
        ys = cy + us * sin_a + v * cos_a
        valid = (xs >= 0) & (xs < w - 1) & (ys >= 0) & (ys < h - 1)
        if not np.any(valid):
            continue
        xi = np.round(xs[valid]).astype(int)
        yi = np.round(ys[valid]).astype(int)
        uv = us[valid]
        inside = mask[yi, xi] > 127
        if not np.any(inside):
            continue
        padded = np.concatenate(([False], inside, [False]))
        starts = np.where(padded[1:] & ~padded[:-1])[0]
        ends = np.where(~padded[1:] & padded[:-1])[0]
        offset = ((r_idx % staggers) / float(staggers)) * stitch_len
        for s_i, e_i in zip(starts, ends):
            u0, u1 = uv[s_i], uv[e_i - 1]
            if u1 - u0 < 3.0:
                continue
            k_start = math.ceil((u0 - offset) / stitch_len)
            pts_u = [u0]
            k = k_start
            while True:
                uk = offset + k * stitch_len
                if uk >= u1 - 2.0:
                    break
                if uk > u0 + 2.0:
                    pts_u.append(uk)
                k += 1
            pts_u.append(u1)
            if r_idx % 2 == 1:
                pts_u = pts_u[::-1]
            for j in range(len(pts_u) - 1):
                ua, ub = pts_u[j], pts_u[j + 1]
                canvas.add_stitch(
                    cx + ua * cos_a - v * sin_a,
                    cy + ua * sin_a + v * cos_a,
                    cx + ub * cos_a - v * sin_a,
                    cy + ub * sin_a + v * cos_a,
                    radius=radius,
                    rgb=rgb,
                    twist_freq=0.72,
                    draw_holes=False,
                )


def _s_curve(cx=340, cy=300, rx=128, ry=105):
    pts = []
    for i in range(60):
        t = i / 59.0
        ang = math.radians(-42 - t * 228)
        pts.append((cx + rx * math.cos(ang), cy - ry + ry * math.sin(ang)))
    for i in range(1, 60):
        t = i / 59.0
        ang = math.radians(-90 + t * 232)
        pts.append((cx + rx * math.cos(ang), cy + ry + ry * math.sin(ang)))
    return pts


def _wave_spine(t):
    return 85 + 510 * t, 300 - 80 * math.cos(math.pi * t)


def render_stitch_panel(stitch_id: str) -> np.ndarray:
    c = StitchCanvas()

    if stitch_id == "running_stitch":
        c.add_polyline(resample_polyline(_s_curve(), 25.0), radius=4.8, rgb=(37, 82, 200))

    elif stitch_id == "bean_stitch":
        pts_s = resample_polyline(_s_curve(), 25.0)
        for i in range(len(pts_s) - 1):
            x0, y0 = pts_s[i]
            x1, y1 = pts_s[i + 1]
            dx, dy = x1 - x0, y1 - y0
            seg_len = max(math.hypot(dx, dy), 1e-6)
            nx, ny = -dy / seg_len, dx / seg_len
            c.add_stitch(x0 - nx * 3.8, y0 - ny * 3.8, x1 - nx * 3.8, y1 - ny * 3.8, radius=4.8, rgb=(30, 68, 178))
            c.add_stitch(x1 + nx * 3.8, y1 + ny * 3.8, x0 + nx * 3.8, y0 + ny * 3.8, radius=4.8, rgb=(42, 88, 210))
            c.add_stitch(x0, y0, x1, y1, radius=5.2, rgb=(37, 82, 200))

    elif stitch_id == "ripple_stitch":
        def leaf_ring(scale, cx=345, cy=285):
            pts = []
            for i in range(85):
                t = 2 * math.pi * i / 84.0
                lx = 190 * scale * (0.55 * math.cos(t) + 0.45 * math.cos(t) * abs(math.cos(t / 2)))
                ly = 135 * scale * math.sin(t) * (0.75 + 0.25 * math.cos(t))
                ang = math.radians(-42)
                pts.append((cx + lx * math.cos(ang) - ly * math.sin(ang), cy + lx * math.sin(ang) + ly * math.cos(ang)))
            return pts

        c.add_polyline(resample_polyline([(145, 515), (218, 425)], 20.0), radius=4.2, rgb=(4, 120, 87))
        for k in range(1, 9):
            c.add_polyline(resample_polyline(leaf_ring(k / 8.0), 17.5), radius=4.0, rgb=(4, 120, 87))

    elif stitch_id == "zigzag_stitch":
        zz_pts = []
        n_peaks = 13
        for i in range(n_peaks):
            x = 95 + (585 - 95) * (i / (n_peaks - 1))
            y = 300 if (i == 0 or i == n_peaks - 1) else 300 + (-82 if i % 2 == 1 else 82)
            zz_pts.append((x, y))
        c.add_polyline(zz_pts, radius=5.6, rgb=(185, 28, 28))

    elif stitch_id == "manual_stitch":
        star_cx, star_cy = 240, 300
        outer_pts = [(star_cx + 165 * math.cos(math.radians(i * 45 - 90)), star_cy + 165 * math.sin(math.radians(i * 45 - 90))) for i in range(8)]
        inner_pts = [(star_cx + 62 * math.cos(math.radians(i * 45 - 67.5)), star_cy + 62 * math.sin(math.radians(i * 45 - 67.5))) for i in range(8)]
        star_poly = []
        for i in range(8):
            star_poly.extend([outer_pts[i], inner_pts[i]])
        star_poly.append(outer_pts[0])
        c.add_polyline(star_poly, radius=4.4, rgb=(109, 40, 217))
        for i in range(8):
            c.add_stitch(star_cx, star_cy, outer_pts[i][0], outer_pts[i][1], radius=4.0, rgb=(124, 58, 237))
            c.add_stitch(inner_pts[i][0], inner_pts[i][1], inner_pts[(i + 1) % 8][0], inner_pts[(i + 1) % 8][1], radius=3.8, rgb=(109, 40, 217))
        f_pts = [(356, 184), (470, 155), (565, 218), (582, 308), (538, 412), (432, 442), (356, 416), (405, 300)]
        for a, b in [(0,1),(1,2),(2,3),(3,4),(4,5),(5,6),(6,7),(7,0),(1,7),(2,7),(3,7),(4,7),(5,7),(1,3),(2,4),(3,5)]:
            c.add_stitch(f_pts[a][0], f_pts[a][1], f_pts[b][0], f_pts[b][1], radius=4.2, rgb=(109, 40, 217))

    elif stitch_id == "satin_column":
        def satin_spine(t):
            return 120 + 440 * t + 60 * math.sin(2 * math.pi * t), 470 - 340 * t - 125 * math.sin(2 * math.pi * t)

        n_sat = 145
        rails_l, rails_r = [], []
        for t in np.linspace(0.0, 1.0, n_sat):
            x, y = satin_spine(t)
            x2, y2 = satin_spine(min(1.0, t + 0.002))
            x1, y1 = satin_spine(max(0.0, t - 0.002))
            tx, ty = x2 - x1, y2 - y1
            tn = max(math.hypot(tx, ty), 1e-6)
            nx, ny = -ty / tn, tx / tn
            hw = 5.0 + 46.0 * (math.sin(math.pi * t) ** 0.72)
            rails_l.append((x + nx * hw, y + ny * hw))
            rails_r.append((x - nx * hw, y - ny * hw))
        for i in range(n_sat - 1):
            c.add_stitch(rails_l[i][0], rails_l[i][1], rails_r[i][0], rails_r[i][1], radius=3.7, rgb=(202, 138, 4), twist_freq=0.68)
            c.add_stitch(rails_r[i][0], rails_r[i][1], rails_l[i + 1][0], rails_l[i + 1][1], radius=3.7, rgb=(217, 150, 14), twist_freq=0.68)

    elif stitch_id == "e_stitch":
        n_e = 21
        e_top, e_bot = [], []
        for i in range(n_e):
            t = i / (n_e - 1)
            x, y = _wave_spine(t)
            x2, y2 = _wave_spine(min(1.0, t + 0.002))
            x1, y1 = _wave_spine(max(0.0, t - 0.002))
            tx, ty = x2 - x1, y2 - y1
            tn = max(math.hypot(tx, ty), 1e-6)
            nx, ny = -ty / tn, tx / tn
            if ny < 0:
                nx, ny = -nx, -ny
            e_top.append((x - nx * 36, y - ny * 36))
            e_bot.append((x + nx * 56, y + ny * 56))
        for i in range(n_e):
            c.add_stitch(e_top[i][0], e_top[i][1], e_bot[i][0], e_bot[i][1], radius=4.8, rgb=(5, 130, 90))
            c.add_stitch(e_bot[i][0], e_bot[i][1], e_top[i][0], e_top[i][1], radius=4.6, rgb=(10, 152, 105))
            if i < n_e - 1:
                c.add_stitch(e_top[i][0], e_top[i][1], e_top[i + 1][0], e_top[i + 1][1], radius=5.0, rgb=(4, 120, 82))

    elif stitch_id == "s_stitch":
        n_ss = 68
        for i in range(n_ss):
            t = i / (n_ss - 1)
            x, y = _wave_spine(t)
            x2, y2 = _wave_spine(min(1.0, t + 0.002))
            x1, y1 = _wave_spine(max(0.0, t - 0.002))
            tx, ty = x2 - x1, y2 - y1
            tn = max(math.hypot(tx, ty), 1e-6)
            ux, uy = tx / tn, ty / tn
            nx, ny = -uy, ux
            s_pts = []
            for k in range(9):
                s = -1.0 + 2.0 * (k / 8.0)
                s_pts.append((x + ux * (15.0 * math.sin(math.pi * s)) + nx * (s * 52.0), y + uy * (15.0 * math.sin(math.pi * s)) + ny * (s * 52.0)))
            c.add_polyline(s_pts, radius=3.8, rgb=(157, 23, 77) if i % 2 == 0 else (182, 34, 94), twist_freq=0.72, draw_holes=False)

    elif stitch_id == "zigzag_satin":
        def zz_spine(t):
            return 95 + 490 * t, 435 - 270 * t + 70 * math.sin(2 * math.pi * t)

        n_zzs = 34
        pts = []
        for i in range(n_zzs):
            t = i / (n_zzs - 1)
            x, y = zz_spine(t)
            x2, y2 = zz_spine(min(1.0, t + 0.002))
            x1, y1 = zz_spine(max(0.0, t - 0.002))
            tx, ty = x2 - x1, y2 - y1
            tn = max(math.hypot(tx, ty), 1e-6)
            nx, ny = -ty / tn, tx / tn
            hw = 34.0 + 26.0 * math.sin(math.pi * t)
            side = 1.0 if i % 2 == 0 else -1.0
            pts.append((x + side * nx * hw, y + side * ny * hw))
        c.add_polyline(pts, radius=4.6, rgb=(234, 88, 12))

    elif stitch_id == "auto_fill":
        mask = np.zeros((600, 680), dtype=np.uint8)
        x1, y1, x2, y2, rc = 130, 90, 550, 510, 58
        cv2.rectangle(mask, (x1 + rc, y1), (x2 - rc, y2), 255, -1)
        cv2.rectangle(mask, (x1, y1 + rc), (x2, y2 - rc), 255, -1)
        for ccx, ccy in [(x1 + rc, y1 + rc), (x2 - rc, y1 + rc), (x1 + rc, y2 - rc), (x2 - rc, y2 - rc)]:
            cv2.circle(mask, (ccx, ccy), rc, 255, -1)
        add_tatami_fill(c, mask, angle_deg=-45.0, row_spacing=5.4, stitch_len=34.0, staggers=4, radius=3.3, rgb=(30, 64, 145))

    elif stitch_id == "circular_fill":
        spiral_pts = []
        b = 6.2 / (2 * math.pi)
        theta = 0.0
        while True:
            r_cur = b * theta
            if r_cur > 220.0:
                break
            spiral_pts.append((340 + r_cur * math.cos(theta), 300 + r_cur * math.sin(theta)))
            theta += min(16.0 / max(r_cur, 8.0), 0.55)
        c.add_polyline(spiral_pts, radius=3.5, rgb=(8, 145, 178), draw_holes=False)

    elif stitch_id == "contour_fill":
        mask = np.zeros((600, 680), dtype=np.uint8)
        heart = []
        for i in range(240):
            t = 2 * math.pi * i / 240.0
            hx = 16 * (math.sin(t) ** 3)
            hy = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
            heart.append([int(round(340 + hx * 14.5)), int(round(288 + hy * 14.5))])
        cv2.fillPoly(mask, [np.array(heart, dtype=np.int32)], 255)
        dist_map = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
        d_cur = 3.0
        while d_cur < dist_map.max() - 2.0:
            lvl = (dist_map >= d_cur).astype(np.uint8) * 255
            contours, _ = cv2.findContours(lvl, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
            for cnt in contours:
                if len(cnt) < 12:
                    continue
                pts_c = [(float(p[0][0]), float(p[0][1])) for p in cnt]
                pts_c.append(pts_c[0])
                c.add_polyline(resample_polyline(pts_c, 15.0), radius=3.6, rgb=(190, 18, 60), draw_holes=False)
            d_cur += 6.6

    elif stitch_id == "cross_stitch":
        grid_n, cell = 17, 26.0
        ox, oy = 340 - (grid_n * cell) / 2.0, 300 - (grid_n * cell) / 2.0
        g_col, r_col = (21, 128, 61), (205, 32, 44)
        pattern = [
            "GGGGGGGGGGGGGGGGG", "G...G...R...G...G", "G..G...RRR...G..G", "G.G...R...R...G.G",
            "GG...R.RRR.R...GG", "G...R.RRRRR.R...G", "G..R.RRR.RRR.R..G", "G.R.RRR...RRR.R.G",
            "G..R.RRR.RRR.R..G", "G...R.RRRRR.R...G", "GG...R.RRR.R...GG", "G.G...R...R...G.G",
            "G..G...RRR...G..G", "G...G...R...G...G", "G..G...RRR...G..G", "G...G...R...G...G",
            "GGGGGGGGGGGGGGGGG",
        ]
        for row in range(grid_n):
            for col in range(grid_n):
                ch = pattern[row][col]
                if ch == ".":
                    continue
                rgb = g_col if ch == "G" else r_col
                x0, y0 = ox + col * cell + 2.5, oy + row * cell + 2.5
                x1, y1 = ox + (col + 1) * cell - 2.5, oy + (row + 1) * cell - 2.5
                c.add_stitch(x0, y1, x1, y0, radius=3.7, rgb=rgb, twist_freq=0.68)
                c.add_stitch(x0, y0, x1, y1, radius=3.7, rgb=rgb, twist_freq=0.68)

    elif stitch_id == "guided_fill":
        mask = np.zeros((600, 680), dtype=np.uint8)
        ang = math.radians(-48)
        ca, sa = math.cos(ang), math.sin(ang)
        leaf = []
        for i in range(180):
            t = 2 * math.pi * i / 180.0
            lx = 225 * (0.55 * math.cos(t) + 0.45 * math.cos(t) * abs(math.cos(t / 2)))
            ly = 160 * math.sin(t) * (0.76 + 0.24 * math.cos(t))
            leaf.append([int(round(350 + lx * ca - ly * sa)), int(round(295 + lx * sa + ly * ca))])
        cv2.fillPoly(mask, [np.array(leaf, dtype=np.int32)], 255)
        for r_idx, v_off in enumerate(np.arange(-220.0, 220.0, 5.8)):
            us = np.arange(-250.0, 250.0, 2.0)
            vs = v_off + 36.0 * np.sin(us / 92.0)
            xs = 350.0 + us * ca - vs * sa
            ys = 295.0 + us * sa + vs * ca
            valid = (xs >= 0) & (xs < 679) & (ys >= 0) & (ys < 599)
            if not np.any(valid):
                continue
            xi, yi = np.round(xs[valid]).astype(int), np.round(ys[valid]).astype(int)
            inside = mask[yi, xi] > 127
            if not np.any(inside):
                continue
            xv, yv = xs[valid], ys[valid]
            padded = np.concatenate(([False], inside, [False]))
            for s_i, e_i in zip(np.where(padded[1:] & ~padded[:-1])[0], np.where(~padded[1:] & padded[:-1])[0]):
                seg_pts = list(zip(xv[s_i:e_i], yv[s_i:e_i]))
                if len(seg_pts) < 4:
                    continue
                if r_idx % 2 == 1:
                    seg_pts = seg_pts[::-1]
                c.add_polyline(resample_polyline(seg_pts, 24.0), radius=3.3, rgb=(29, 78, 216), draw_holes=False)
        vein_us = np.linspace(-235, 195, 40)
        vein_pts = [(350.0 + u * ca - (36.0 * math.sin(u / 92.0)) * sa, 295.0 + u * sa + (36.0 * math.sin(u / 92.0)) * ca) for u in vein_us]
        c.add_polyline(resample_polyline(vein_pts, 18.0), radius=4.2, rgb=(37, 99, 235))

    elif stitch_id == "linear_gradient_fill":
        x_l, x_r, y_t, y_b = 80.0, 600.0, 155.0, 445.0
        for rgb, dense_left in [((29, 78, 216), True), ((162, 28, 175), False)]:
            x, r_idx = x_l, 0
            while x <= x_r:
                t = (x - x_l) / (x_r - x_l)
                sp = 4.6 + 26.0 * (t ** 1.35) if dense_left else 4.6 + 26.0 * ((1.0 - t) ** 1.35)
                if (dense_left and t < 0.88) or ((not dense_left) and t > 0.12):
                    ys = [y_t]
                    yc = y_t + ((r_idx % 4) / 4.0) * 32.0
                    while yc < y_b - 4.0:
                        if yc > y_t + 4.0:
                            ys.append(yc)
                        yc += 32.0
                    ys.append(y_b)
                    if r_idx % 2 == 1:
                        ys = ys[::-1]
                    for j in range(len(ys) - 1):
                        c.add_stitch(x, ys[j], x, ys[j + 1], radius=3.1, rgb=rgb, twist_freq=0.72, draw_holes=False)
                x += sp
                r_idx += 1

    elif stitch_id == "meander_fill":
        hex_pts = [(340 + 222 * math.cos(math.radians(60 * k)), 300 + 222 * math.sin(math.radians(60 * k))) for k in range(6)]
        mask = np.zeros((600, 680), dtype=np.uint8)
        cv2.fillPoly(mask, [np.array(hex_pts, dtype=np.int32)], 255)
        mask_in = cv2.erode(mask, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21)))

        def hilbert_d2xy(n, d):
            x = y = 0
            s, t = 1, d
            while s < n:
                rx = 1 & (t // 2)
                ry = 1 & (t ^ rx)
                if ry == 0:
                    if rx == 1:
                        x, y = s - 1 - x, s - 1 - y
                    x, y = y, x
                x += s * rx
                y += s * ry
                t //= 4
                s *= 2
            return x, y

        order_n = 16
        raw_h = []
        for d in range(order_n * order_n):
            gx, gy = hilbert_d2xy(order_n, d)
            raw_h.append((
                340 - 210 + (gx + 0.5) * (420.0 / order_n) + 5.5 * math.sin(gy * 1.7 + gx * 0.9),
                300 - 210 + (gy + 0.5) * (420.0 / order_n) + 5.5 * math.cos(gx * 1.5 - gy * 1.1),
            ))
        cur = raw_h
        for _ in range(3):
            nxt = [cur[0]]
            for i in range(len(cur) - 1):
                x0, y0 = cur[i]
                x1, y1 = cur[i + 1]
                nxt.append((0.75 * x0 + 0.25 * x1, 0.75 * y0 + 0.25 * y1))
                nxt.append((0.25 * x0 + 0.75 * x1, 0.25 * y0 + 0.75 * y1))
            nxt.append(cur[-1])
            cur = nxt
        buf = []
        for px, py in cur:
            ix, iy = int(round(px)), int(round(py))
            if 0 <= ix < 680 and 0 <= iy < 600 and mask_in[iy, ix] > 127:
                buf.append((px, py))
            else:
                if len(buf) >= 2:
                    c.add_polyline(resample_polyline(buf, 14.0), radius=3.8, rgb=(22, 101, 52))
                buf = []
        if len(buf) >= 2:
            c.add_polyline(resample_polyline(buf, 14.0), radius=3.8, rgb=(22, 101, 52))
        c.add_polyline(resample_polyline(hex_pts + [hex_pts[0]], 16.0), radius=4.2, rgb=(22, 101, 52))

    elif stitch_id == "tartan_fill":
        mask = np.zeros((600, 680), dtype=np.uint8)
        cv2.rectangle(mask, (135, 95), (545, 505), 255, -1)
        bands = [(48, (185, 28, 28)), (36, (30, 58, 138)), (36, (22, 101, 52)), (10, (234, 179, 8)), (22, (30, 58, 138))]
        period = sum(w for w, _ in bands)

        def band_color(pos):
            p, acc = pos % period, 0.0
            for bw, col in bands:
                if p < acc + bw:
                    return col
                acc += bw
            return bands[0][1]

        def add_pass(angle_deg, row_sp, st_len, rad_t, twill=False):
            ca, sa = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
            diag = math.hypot(680, 600)
            for r_idx, v in enumerate(np.arange(-diag / 2.0, diag / 2.0, row_sp)):
                col = band_color(v + 500.0)
                us = np.arange(-diag / 2.0, diag / 2.0, 1.5)
                xs, ys = 340.0 + us * ca - v * sa, 300.0 + us * sa + v * ca
                valid = (xs >= 0) & (xs < 679) & (ys >= 0) & (ys < 599)
                if not np.any(valid):
                    continue
                xi, yi = np.round(xs[valid]).astype(int), np.round(ys[valid]).astype(int)
                inside = mask[yi, xi] > 127
                if not np.any(inside):
                    continue
                uv = us[valid]
                padded = np.concatenate(([False], inside, [False]))
                for s_i, e_i in zip(np.where(padded[1:] & ~padded[:-1])[0], np.where(~padded[1:] & padded[:-1])[0]):
                    u_cur, u1 = uv[s_i], uv[e_i - 1]
                    while u_cur < u1 - 1.5:
                        u_nxt = min(u1, u_cur + st_len)
                        draw_it = not (twill and col != (234, 179, 8) and ((int((u_cur + 500.0) / 22.0) + (r_idx // 3)) % 2) == 1)
                        if draw_it:
                            c.add_stitch(
                                340.0 + u_cur * ca - v * sa, 300.0 + u_cur * sa + v * ca,
                                340.0 + u_nxt * ca - v * sa, 300.0 + u_nxt * sa + v * ca,
                                radius=rad_t, rgb=col, twist_freq=0.72, draw_holes=False,
                            )
                        u_cur = u_nxt

        add_pass(45.0, 5.2, 26.0, 3.2, twill=False)
        add_pass(-45.0, 5.6, 22.0, 3.1, twill=True)

    elif stitch_id == "legacy_fill":
        mask = np.zeros((600, 680), dtype=np.uint8)
        cv2.fillPoly(mask, [np.array([[155, 85], [305, 85], [305, 365], [545, 365], [545, 515], [155, 515]], dtype=np.int32)], 255)
        add_tatami_fill(c, mask, angle_deg=0.0, row_spacing=5.6, stitch_len=32.0, staggers=4, radius=3.3, rgb=(71, 85, 105))
        c.add_stitch(305, 225, 435, 365, radius=2.6, rgb=(51, 65, 85), twist_freq=0.65, draw_holes=True)

    else:
        raise ValueError(f"Unknown stitch_id: {stitch_id}")

    return c.render()
