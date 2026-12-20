import os
import logging
from flask import current_app, render_template
from weasyprint import HTML, CSS
from .files import enforce_demo_storage_quota

# --- NOISE REDUCTION ---
# WeasyPrint is very chatty with Tailwind CSS variables. 
# We silence it here at the source to ensure clean system logs.
logging.getLogger('weasyprint').setLevel(logging.ERROR)

def save_pdf_from_html(template_path: str, context: dict, filename: str, subfolder: str):
    """
    Brain: Converts HTML to a PDF file on disk.
    Uses direct CSS injection by manually pointing to tailwind.css on disk.
    """
    enforce_demo_storage_quota()
    app_path = current_app.root_path
    
    # 1. Inject Environment Flags into the data package
    context_data = context.copy()
    context_data['is_pdf_mode'] = True
    context_data['physical_root'] = app_path # For CSS resolution
    context_data['physical_upload_root'] = current_app.config['UPLOAD_FOLDER'] # For Image resolution
    
    # 2. Render the HTML string
    html_string = render_template(template_path, **context_data)
    
    # 3. Pathing for CSS and Output
    css_path = os.path.join(app_path, 'static', 'css', 'tailwind.css')

    # 4. Target the root-level data/uploads folder
    target_dir = os.path.join(current_app.config['UPLOAD_FOLDER'], subfolder)
    os.makedirs(target_dir, exist_ok=True)
    output_path = os.path.join(target_dir, filename)

    # 5. Generate
    # base_url=app_path allows WeasyPrint to resolve /static/ as a local folder
    HTML(string=html_string, base_url=app_path).write_pdf(
        target=output_path,
        zoom=1,
        stylesheets=[CSS(css_path)],
        pdf_forms=True
    )

    return filename