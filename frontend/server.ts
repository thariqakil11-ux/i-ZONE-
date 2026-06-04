import express from "express";
import multer from "multer";
import path from "path";
import { fileURLToPath } from "url";
import { createRequire } from "module";
import { createServer as createViteServer } from "vite";
import { GoogleGenAI } from "@google/genai";

const require = createRequire(import.meta.url);
const pdfParse = require("pdf-parse");

const app = express();
const PORT = 3000;
const upload = multer({ storage: multer.memoryStorage() });

// In-memory store for the current document text
let currentDocText = "";
let currentDocName = "";

async function startServer() {
  // API Routes
  app.use(express.json());

  app.post("/api/upload", upload.single("file"), async (req, res) => {
    try {
      if (!req.file) {
        return res.status(400).json({ error: "No file uploaded" });
      }

      const data = await pdfParse(req.file.buffer);
      currentDocText = data.text;
      currentDocName = req.file.originalname;

      if (currentDocText.trim().length < 100) {
        return res.status(400).json({ error: "Text extraction failed or document too short." });
      }

      res.json({ 
        message: "Document processed successfully", 
        fileName: currentDocName,
        charCount: currentDocText.length 
      });
    } catch (error) {
      console.error("Upload error:", error);
      res.status(500).json({ error: "Failed to process PDF" });
    }
  });

  app.get("/api/summarize", async (req, res) => {
    try {
      if (!currentDocText) {
        return res.status(400).json({ error: "No document uploaded" });
      }

      const ai = new GoogleGenAI({ apiKey: process.env.GEMINI_API_KEY || "" });
      const response = await ai.models.generateContent({
        model: "gemini-2.0-flash-exp",
        contents: `Summarize the following content in clear bullet points:\n\n${currentDocText.substring(0, 30000)}`,
      });

      res.json({ summary: response.text });
    } catch (error) {
      console.error("Summarize error:", error);
      res.status(500).json({ error: "Failed to summarize" });
    }
  });

  app.get("/api/extract", async (req, res) => {
    try {
      if (!currentDocText) {
        return res.status(400).json({ error: "No document uploaded" });
      }

      const ai = new GoogleGenAI({ apiKey: process.env.GEMINI_API_KEY || "" });
      const response = await ai.models.generateContent({
        model: "gemini-2.0-flash-exp",
        contents: `Extract the following from the content:
- important dates
- key decisions
- risks

Return in clean bullet format.

Content:
${currentDocText.substring(0, 30000)}`,
      });

      res.json({ data: response.text });
    } catch (error) {
      console.error("Extract error:", error);
      res.status(500).json({ error: "Failed to extract info" });
    }
  });

  app.post("/api/compare", upload.array("files"), async (req, res) => {
    try {
      const files = req.files as Express.Multer.File[];
      if (!files || files.length < 2) {
        return res.status(400).json({ error: "Please upload at least 2 files to compare" });
      }

      const texts = await Promise.all(files.map(async (file) => {
        const data = await pdfParse(file.buffer);
        return `Document: ${file.originalname}\nContent: ${data.text.substring(0, 10000)}`;
      }));

      const ai = new GoogleGenAI({ apiKey: process.env.GEMINI_API_KEY || "" });
      const response = await ai.models.generateContent({
        model: "gemini-2.0-flash-exp",
        contents: `Compare these documents and find:
- differences
- missing sections
- unusual structure

Documents:
${texts.join("\n\n---\n\n")}`,
      });

      res.json({ comparison: response.text });
    } catch (error) {
      console.error("Compare error:", error);
      res.status(500).json({ error: "Failed to compare documents" });
    }
  });

  // Vite middleware for development
  if (process.env.NODE_ENV !== "production") {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: "spa",
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.join(process.cwd(), "dist");
    app.use(express.static(distPath));
    app.get("*", (req, res) => {
      res.sendFile(path.join(distPath, "index.html"));
    });
  }

  app.listen(PORT, "0.0.0.0", () => {
    console.log(`Server running on http://localhost:${PORT}`);
  });
}

startServer();
