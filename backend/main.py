from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import os
import uuid
import fitz
import camelot
from PIL import Image as PILImage
from transformers import pipeline, BlipProcessor, BlipForConditionalGeneration
from langchain.schema import Document
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_community.vectorstores import FAISS
import pytesseract
from pdf2image import convert_from_path
import numpy as np  # Add this import

# Windows paths (adjust as needed)
pytesseract.pytesseract.tesseract_cmd = r'C:\ Program Files\Tesseract-OCR\tesseract.exe'
POPPLER_PATH = r'C:\poppler\Library\bin'

app = FastAPI()

# CORS for React frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Static files for images
os.makedirs("uploads", exist_ok=True)
os.makedirs("extracted_images", exist_ok=True)
app.mount("/images", StaticFiles(directory="extracted_images"), name="images")

# Global storage for sessions
sessions = {}

# Load models once
print("Loading AI models...")
blip_processor = BlipProcessor.from_pretrained("Salesforce/blip-image-captioning-base")
blip_model = BlipForConditionalGeneration.from_pretrained("Salesforce/blip-image-captioning-base")
embeddings = HuggingFaceEmbeddings(model_name="sentence-transformers/all-MiniLM-L6-v2")
llm_pipeline = pipeline("text2text-generation", model="google/flan-t5-base", max_length=256)
print("Models loaded successfully!")

# Request models
class QueryRequest(BaseModel):
    session_id: str
    query: str

class QueryResponse(BaseModel):
    answer: str
    sources: list

# Helper functions
def caption_image(img_path):
    try:
        image = PILImage.open(img_path).convert('RGB')
        inputs = blip_processor(image, return_tensors="pt")
        out = blip_model.generate(**inputs, max_length=50)
        return blip_processor.decode(out[0], skip_special_tokens=True)
    except Exception as e:
        print(f"Image captioning error: {e}")
        return "image"

def save_pixmap_safe(pix, img_name):
    try:
        if pix.n > 4:
            pix = fitz.Pixmap(fitz.csRGB, pix)
        elif pix.alpha:
            pix = fitz.Pixmap(pix, 0)
        pix.save(img_name)
        return True
    except Exception as e:
        print(f"Image save error: {e}")
        return False

def process_pdf(pdf_path, session_id):
    texts, tables, images, docs, all_tables = [], [], [], [], []
    doc = fitz.open(pdf_path)
    
    print(f"Processing PDF with {len(doc)} pages...")
    
    for i, page in enumerate(doc):
        text = page.get_text("text")
        if text.strip():
            doc_obj = Document(
                page_content=text,
                metadata={"type": "text", "page": i+1}
            )
            texts.append(doc_obj)
            docs.append(doc_obj)
        
        for img_index, img in enumerate(page.get_images(full=True)):
            xref = img[0]
            pix = fitz.Pixmap(doc, xref)
            img_name = f"extracted_images/{session_id}page{i+1}img{img_index+1}.png"
            
            if save_pixmap_safe(pix, img_name):
                caption = caption_image(img_name)
                description = f"Image showing: {caption}. Visual content: {caption}. Page {i+1}."
                
                img_doc = Document(
                    page_content=description,
                    metadata={
                        "type": "image",
                        "page": i+1,
                        "path": img_name,
                        "caption": caption
                    }
                )
                images.append(img_doc)
                docs.append(img_doc)
    
    # Extract tables
    try:
        tables_obj = camelot.read_pdf(pdf_path, pages="all")
        for i, table in enumerate(tables_obj):
            df = table.df
            table_doc = Document(
                page_content=df.to_string(),
                metadata={"type": "table", "table_id": i+1, "page": table.page}
            )
            tables.append(table_doc)
            docs.append(table_doc)
            all_tables.append(df.to_dict('records'))
    except Exception as e:
        print(f"Table extraction error: {e}")
    
    print(f"Extracted: {len(texts)} text pages, {len(images)} images, {len(tables)} tables")
    return texts, tables, images, docs, all_tables

# API Endpoints
@app.get("/")
async def root():
    return {"status": "running", "message": "PDF Q&A Backend"}

@app.post("/upload")
async def upload_pdf(file: UploadFile = File(...)):
    if not file.filename.endswith('.pdf'):
        raise HTTPException(400, "Only PDF files allowed")
    
    session_id = str(uuid.uuid4())
    file_path = f"uploads/{session_id}.pdf"
    
    print(f"Uploading file: {file.filename}")
    
    with open(file_path, "wb") as f:
        f.write(await file.read())
    
    # Process PDF
    try:
        texts, tables, images, docs, all_tables = process_pdf(file_path, session_id)
        
        if not docs:
            raise HTTPException(400, "Could not extract content from PDF")
        
        # Build vectorstore
        vectorstore = FAISS.from_documents(docs, embeddings)
        
        # Store session
        sessions[session_id] = {
            "vectorstore": vectorstore,
            "texts": texts,
            "tables": tables,
            "images": images,
            "all_tables": all_tables,
            "history": []
        }
        
        return {
            "session_id": session_id,
            "stats": {
                "text_pages": len(texts),
                "tables": len(tables),
                "images": len(images)
            }
        }
    except Exception as e:
        print(f"Processing error: {str(e)}")
        raise HTTPException(500, f"Processing failed: {str(e)}")

@app.post("/query", response_model=QueryResponse)
async def query_pdf(request: QueryRequest):
    if request.session_id not in sessions:
        raise HTTPException(404, "Session not found")
    
    session = sessions[request.session_id]
    vectorstore = session["vectorstore"]
    
    print(f"Query: {request.query}")
    
    # Retrieve
    retrieved_with_scores = vectorstore.similarity_search_with_score(request.query, k=5)
    
    if not retrieved_with_scores:
        return QueryResponse(answer="No relevant content found.", sources=[])
    
    retrieved = [doc for doc, score in retrieved_with_scores]
    scores = [score for doc, score in retrieved_with_scores]
    
    # Build context
    text_context = "\n\n".join([
        doc.page_content[:500] 
        for doc in retrieved 
        if doc.metadata.get("type") in ["text", "ocr_text", "table"]
    ])
    
    # Generate answer
    if text_context:
        prompt = f"""Answer based on context. Be concise.

Context: {text_context}

Question: {request.query}

Answer:"""
        try:
            answer = llm_pipeline(prompt)[0]['generated_text']
        except Exception as e:
            print(f"LLM error: {e}")
            answer = f"Here's what I found: {text_context[:300]}..."
    else:
        answer = "Found relevant images. See sources below."
    
    # Format sources - CONVERT NUMPY FLOATS TO PYTHON FLOATS
    sources = []
    for doc, score in zip(retrieved, scores):
        meta = doc.metadata
        # Convert numpy.float32 to Python float
        similarity = float(max(0, 100 - (score * 10)))
        
        source = {
            "type": meta.get("type"),
            "page": int(meta.get("page", 0)),  # Also convert to int
            "similarity": round(similarity, 1),
            "content": doc.page_content[:500]
        }
        
        if meta.get("type") == "image":
            image_filename = os.path.basename(meta.get('path'))
            source["image_url"] = f"http://localhost:8000/images/{image_filename}"
            source["caption"] = meta.get("caption")
        elif meta.get("type") == "table":
            table_id = meta.get("table_id", 1) - 1
            if 0 <= table_id < len(session["all_tables"]):
                source["table_data"] = session["all_tables"][table_id]
        
        sources.append(source)
    
    # Save to history
    session["history"].append({
        "query": request.query,
        "answer": answer,
        "sources": sources
    })
    
    print(f"Returning {len(sources)} sources")
    return QueryResponse(answer=answer, sources=sources)

@app.get("/sessions/{session_id}/history")
async def get_history(session_id: str):
    if session_id not in sessions:
        raise HTTPException(404, "Session not found")
    return sessions[session_id]["history"]


@app.get("/extracted_images/{image_name}")
async def get_extracted_image(image_name: str):
    # Implement logic to retrieve the extracted image by name
    return {"image_name": image_name}

if __name__ == "__main__":
    import uvicorn
    print("Starting PDF Q&A Backend...")
    uvicorn.run(app, host="127.0.0.1", port=8000)
