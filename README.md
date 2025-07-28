# 🎬 Konperter Yutub – YouTube to MP4 Converter

A modern web app that allows users to convert YouTube videos to downloadable MP4 files with selectable resolutions. Built with **Flask (backend)** and **Bun + Next.js + Tailwind CSS (frontend)**.

---

## ✨ Features

- 🔍 Paste YouTube link to preview video details
- 📺 Choose from multiple quality options (up to 720p)
- 🎵 Merges adaptive video/audio streams using FFmpeg
- 📁 Downloads stored in `static/converted` directory
- ⏳ Auto-delete converted files after 1 hour
- ⚡ Clean UI built with Tailwind and Shadcn UI

---

## 🛠️ Tech Stack

- **Frontend**: Next.js 14 (App Router), Tailwind CSS, Shadcn UI
- **Backend**: Python + Flask
- **Video Processing**: FFmpeg

---

## 🚀 Getting Started

### 1. Clone the Repository

```bash
git clone https://github.com/yorunaka/konperter-yutub.git
cd konperter-yutub
```

---

### 2. Backend Setup (Flask)

#### 📦 Install Python dependencies

```bash
cd backend
pip install -r requirements.txt
```

#### ▶️ Run the Flask server

```bash
python app.py
```

The backend will be available at:  
`http://127.0.0.1:5000`

---

### 3. Frontend Setup (Bun + Next.js)

```bash
cd frontend
bun install
bun run dev
```

The frontend will be served at:  
`http://localhost:3000`

---

## 📂 Folder Structure

```
konperter-yutub/
├── backend/
│   ├── app.py
│   ├── static/
│   │   └── converted/ 
├── frontend/
│   ├── pages/
│   │   └── index.tsx
│   ├── reducers/
│   │   └── videoReducer.ts
│   └── components/
│       └── ui/           
```

---

## 🧹 Auto File Cleanup

Converted `.mp4` files are automatically deleted **1 hour after** being saved using a background thread.

---

## ⚠️ Warnings

- Ensure `ffmpeg` is installed and available in your system PATH.
- YouTube video downloads must follow [YouTube's Terms of Service](https://www.youtube.com/t/terms).


## 📄 License

This project is licensed under the MIT License.
