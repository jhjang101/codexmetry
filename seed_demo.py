import os
import shutil
from datetime import date, datetime, timedelta
from dateutil.relativedelta import relativedelta
from zoneinfo import ZoneInfo
from flask import g
from flask_login import login_user
from sqlalchemy import select

from app import create_app
from app.extensions import db
from app.models import (
    User, Client, Vendor, Product, OrderRegistry, Quote,
    Expense, Adjustment, AuditLog
)
from app.services.settings_service import (
    MetadataService, PoTypeService, ProductCategoryService,
    ExpenseCategoryService, PaymentTypeService, AdjustmentCategoryService,
    CarrierService
)
from app.services.clients_service import ClientService
from app.services.vendors_service import VendorService
from app.services.products_service import ProductService
from app.services.quotes_service import QuoteService
from app.services.purchase_orders_service import PurchaseOrderService
from app.services.invoices_service import InvoiceService
from app.services.payments_service import PaymentService
from app.services.expenses_service import ExpenseService
from app.services.adjustments_service import AdjustmentService
from app.utils.docs import _calculate_v_digit


def make_doc_number(prefix: str, doc_date: date, seq: int, padding: int = 3) -> str:
    """Generates a valid YYQSSSV document number matching doc_date."""
    yy = doc_date.strftime('%y')
    q = (doc_date.month - 1) // 3 + 1
    body = f"{yy}{q}{str(seq).zfill(padding)}"
    return f"{prefix}-{body}{_calculate_v_digit(body)}"


def rel_date(today: date, months_ago: int, day: int) -> date:
    """Returns a valid date offset by months_ago, never in the future."""
    base = today.replace(day=1) - relativedelta(months=months_ago)
    result = base.replace(day=min(day, 28))
    return min(result, today)


def seed_demo():
    app = create_app()

    with app.app_context():
        # Guard 1: Only run when DEMO_MODE is explicitly enabled
        if not app.config.get('DEMO_MODE'):
            print("DEMO_MODE is not enabled. Skipping demo seed.")
            return

        # Guard 2: Never touch a database that already contains business data
        has_data = any(
            db.session.execute(select(model.id).limit(1)).first() is not None
            for model in (Client, Vendor, OrderRegistry, Quote, Expense, Adjustment)
        )
        if has_data:
            print("Database already contains data. Skipping demo seed.")
            return

        demo_user = db.session.execute(
            select(User).filter_by(is_root=True)
        ).scalar_one_or_none()
        if not demo_user:
            print("Root user not found. Run 'flask seed-db' first.")
            return

        # Polish demo user profile for generated PDFs (Quoted by / Attn.)
        if not demo_user.full_name:
            demo_user.full_name = "Demo Admin"
        if not demo_user.phone_number:
            demo_user.phone_number = "(123) 456-7890"
        db.session.commit()

        print("Seeding demo sandbox data...")

        with app.test_request_context():
            login_user(demo_user)

            # Copy default logo into uploads/logos/
            logo_src = os.path.join(app.root_path, 'static', 'images', 'logo_default.svg')
            logos_dir = os.path.join(app.config['UPLOAD_FOLDER'], 'logos')
            os.makedirs(logos_dir, exist_ok=True)
            logo_filename = 'demo_logo.svg'
            if os.path.exists(logo_src):
                shutil.copy2(logo_src, os.path.join(logos_dir, logo_filename))
            else:
                logo_filename = None

            # 1. Company Metadata
            tz_name = 'America/Chicago'
            today = datetime.now(ZoneInfo(tz_name)).date()

            quote_terms = (
                "• Lead time is 2-3 weeks upon receipt of Purchase Order.\n"
                "• All orders are subject to standard shipping and handling fees."
            )
            invoice_terms = (
                "• Please reference the Invoice Number on all checks and wire transfers.\n"
                "• Thank you for your business."
            )
            po_terms = (
                "• Please confirm receipt of this Purchase Order and provide estimated ship date and tracking information.\n"
                "• Include PO Number on all packing slips and invoices."
            )

            MetadataService.update_metadata({
                'company_name': 'CODEXMETRY',
                'address': '420 West Fulton Market, Suite 800\nChicago, IL 60606',
                'payable_address': 'CODEXMETRY\nAttn: Accounts Receivable\nPO Box 55042\nChicago, IL 60680-5042',
                'shipping_address': 'CODEXMETRY - Dock B\n1850 W Carroll Ave\nChicago, IL 60606',
                'company_email': 'info@example.com',
                'company_phone': '(123) 456-7890',
                'company_fax': '',
                'timezone': tz_name,
                'invoice_threshold': 1000,  # $10.00
                'doc_padding': 3,
                'bank_account_name': 'Codexmetry LLC',
                'bank_name': 'Example National Bank',
                'bank_swift': 'EXNBUS33667',
                'bank_routing': '123456789',
                'bank_account': '0001234325',
                'default_net_days': 30,
                'default_quote_expiry_days': 30,
                'default_quote_terms': quote_terms,
                'default_invoice_terms': invoice_terms,
                'default_po_terms': po_terms,
                'show_quote_signature': '1',
                'company_logo': logo_filename,
            })

            # Populate Flask g context for WeasyPrint template rendering
            g.metadata = MetadataService.get_by_id(1)
            g.office_tz = tz_name

            # 2. Lookups
            po_direct = PoTypeService.add(type='Direct')
            po_distributor = PoTypeService.add(type='Distributor')
            PoTypeService.add(type='E-Commerce')
            PoTypeService.add(type='Government')

            cat_hw = ProductCategoryService.add(type='Hardware', is_revenue=True)
            cat_acc = ProductCategoryService.add(type='Accessories', is_revenue=True)
            cat_svc = ProductCategoryService.add(type='Services', is_revenue=True)
            cat_shp = ProductCategoryService.add(type='Shipping & Handling', is_revenue=False)
            cat_tax = ProductCategoryService.add(type='Sales Tax', is_revenue=False)

            exp_raw = ExpenseCategoryService.add(type='Raw Materials', is_cogs=True)
            exp_sub = ExpenseCategoryService.add(type='Manufacturing / Subcontract', is_cogs=True)
            ExpenseCategoryService.add(type='Freight & Shipping', is_cogs=True)
            exp_sw = ExpenseCategoryService.add(type='Software & Subscriptions', is_cogs=False)
            ExpenseCategoryService.add(type='Office Supplies', is_cogs=False)
            ExpenseCategoryService.add(type='Travel & Meals', is_cogs=False)
            ExpenseCategoryService.add(type='Utilities & Rent', is_cogs=False)

            pay_ach = PaymentTypeService.add(type='ACH Transfer')
            PaymentTypeService.add(type='Check')
            PaymentTypeService.add(type='Credit Card')
            pay_wire = PaymentTypeService.add(type='Wire Transfer')

            adj_int = AdjustmentCategoryService.add(type='Bank Interest')
            adj_fee = AdjustmentCategoryService.add(type='Processing Fee')
            AdjustmentCategoryService.add(type='Currency Exchange')
            AdjustmentCategoryService.add(type='Miscellaneous')

            CarrierService.add(type='DHL')
            car_fedex = CarrierService.add(type='FedEx')
            car_ups = CarrierService.add(type='UPS')
            CarrierService.add(type='USPS')

            # 3. Clients
            c_acme = ClientService.add_client(
                {
                    'company_name': 'Acme Automation - Chicago',
                    'primary_address': '1200 Industrial Pkwy, Bldg A\nChicago, IL 60608',
                    'shipping_address': 'Acme Automation - Receiving Dock 3\n1204 Industrial Pkwy\nChicago, IL 60608',
                    'billing_address': 'Acme Automation\nAttn: Accounts Payable\n1200 Industrial Pkwy, Suite 400\nChicago, IL 60608',
                },
                [
                    {'first_name': 'Elena', 'last_name': 'Rostova', 'email': 'elena.rostova@acme-demo.example', 'phone': '(312) 555-0112'},
                    {'first_name': 'Marcus', 'last_name': 'Vance', 'email': 'ap@acme-demo.example', 'phone': '(312) 555-0119'},
                ]
            )
            c_mwr = ClientService.add_client(
                {
                    'company_name': 'Midwest Robotics Lab',
                    'primary_address': '350 Research Dr, Room 210\nMadison, WI 53706',
                    'shipping_address': 'Midwest Robotics Lab - Central Receiving\n355 Research Dr\nMadison, WI 53706',
                    'billing_address': 'Midwest Robotics Lab\nAttn: Finance Office\nPO Box 4120\nMadison, WI 53701-4120',
                },
                [
                    {'first_name': 'David', 'last_name': 'Kim', 'email': 'd.kim@mwr-demo.example', 'phone': '(608) 555-0144'},
                ]
            )
            c_sbs = ClientService.add_client(
                {
                    'company_name': 'Summit BioSystems',
                    'primary_address': '890 Tech Center Blvd\nAustin, TX 78701',
                    'shipping_address': 'Summit BioSystems - Warehouse C\n892 Tech Center Blvd\nAustin, TX 78701',
                    'billing_address': 'Summit BioSystems Inc.\nAttn: Accounts Payable\n890 Tech Center Blvd, Floor 5\nAustin, TX 78701',
                },
                [
                    {'first_name': 'Sarah', 'last_name': 'Jenkins', 'email': 's.jenkins@summit-demo.example', 'phone': '(512) 555-0183'},
                ]
            )
            c_gld = ClientService.add_client(
                {
                    'company_name': 'Great Lakes Distributors',
                    'primary_address': '500 Commerce Way\nMilwaukee, WI 53202',
                    'shipping_address': 'Great Lakes Distributors - Dock 1\n502 Commerce Way\nMilwaukee, WI 53202',
                    'billing_address': 'Great Lakes Distributors LLC\nAttn: AP Dept\n500 Commerce Way, Suite 220\nMilwaukee, WI 53202',
                },
                [
                    {'first_name': 'Tom', 'last_name': 'Miller', 'email': 'billing@gld-demo.example', 'phone': '(414) 555-0167'},
                ]
            )

            # 4. Vendors
            v_pacific = VendorService.add_vendor(
                {
                    'company_name': 'Pacific Components Supply',
                    'url': 'https://pacific-demo.example',
                    'address': '740 Harbor Industrial Way\nPortland, OR 97209',
                },
                [{'first_name': 'Hannah', 'last_name': 'Chen', 'email': 'sales@pacific-demo.example', 'phone': '(503) 555-0131'}]
            )
            v_heartland = VendorService.add_vendor(
                {
                    'company_name': 'Heartland Precision Machining',
                    'url': 'https://heartland-demo.example',
                    'address': '2100 Foundry Rd\nRockford, IL 61109',
                },
                [{'first_name': 'Robert', 'last_name': 'Hayes', 'email': 'quotes@heartland-demo.example', 'phone': '(815) 555-0155'}]
            )
            VendorService.add_vendor(
                {
                    'company_name': 'Metro Freight Logistics',
                    'url': 'https://metrofreight-demo.example',
                    'address': '950 Cargo Blvd\nElk Grove Village, IL 60007',
                },
                [{'first_name': 'Lisa', 'last_name': 'Patel', 'email': 'dispatch@metrofreight-demo.example', 'phone': '(847) 555-0172'}]
            )
            v_cloud = VendorService.add_vendor(
                {
                    'company_name': 'CloudStack Office Tools',
                    'url': 'https://cloudstack-demo.example',
                    'address': '100 Market St, Suite 1200\nSan Francisco, CA 94105',
                },
                [{'first_name': 'Support', 'last_name': 'Team', 'email': 'billing@cloudstack-demo.example', 'phone': '(415) 555-0190'}]
            )

            # 5. Products
            p_opt = ProductService.add_product({'name': 'Precision Optical Sensor Module', 'catalog_number': 'OPT-200', 'category_id': cat_hw.id, 'default_unit_price': '$1,250.00', 'document_placement': 'Lineitem'})
            p_ctl = ProductService.add_product({'name': 'Industrial Controller Unit v2', 'catalog_number': 'CTL-450', 'category_id': cat_hw.id, 'default_unit_price': '$2,400.00', 'document_placement': 'Lineitem'})
            p_brk = ProductService.add_product({'name': 'Stainless Mounting Bracket Kit', 'catalog_number': 'ACC-110', 'category_id': cat_acc.id, 'default_unit_price': '$85.00', 'document_placement': 'Lineitem'})
            p_cbl = ProductService.add_product({'name': 'Shielded Interface Cable (5m)', 'catalog_number': 'ACC-125', 'category_id': cat_acc.id, 'default_unit_price': '$45.00', 'document_placement': 'Lineitem'})
            p_cal = ProductService.add_product({'name': 'Calibration & Certification', 'catalog_number': 'SVC-300', 'category_id': cat_svc.id, 'default_unit_price': '$350.00', 'document_placement': 'Lineitem'})
            p_ins = ProductService.add_product({'name': 'On-Site Installation Support', 'catalog_number': 'SVC-310', 'category_id': cat_svc.id, 'default_unit_price': '$1,500.00', 'document_placement': 'Lineitem'})
            p_gnd = ProductService.add_product({'name': 'Ground Freight & Handling', 'catalog_number': 'SHP-001', 'category_id': cat_shp.id, 'default_unit_price': '$65.00', 'document_placement': 'Shipping'})
            p_air = ProductService.add_product({'name': 'Express Air Shipping', 'catalog_number': 'SHP-002', 'category_id': cat_shp.id, 'default_unit_price': '$145.00', 'document_placement': 'Shipping'})
            ProductService.add_product({'name': 'Sales Tax', 'catalog_number': 'TAX-001', 'category_id': cat_tax.id, 'default_unit_price': '$0.00', 'document_placement': 'Tax'})

            sys_dep = db.session.execute(
                select(Product).where(Product.is_system == True, Product.catalog_number == 'SYS-DEP')
            ).scalar_one()

            # --- ORDER 1: Completed (Full Lifecycle + Auto Write-off) ---
            q1_date = rel_date(today, 2, 5)
            po1_date = rel_date(today, 2, 10)
            exp1_date = rel_date(today, 2, 12)
            inv1_date = rel_date(today, 2, 18)
            pay1_date = rel_date(today, 1, 2)

            q1 = QuoteService.add_quote(
                {
                    'client_id': c_acme.id,
                    'quote_number': make_doc_number('Q', q1_date, 1),
                    'quote_date': q1_date.isoformat(),
                    'expiration_date': (q1_date + timedelta(days=30)).isoformat(),
                    'status': 'draft',
                    'note': 'Initial proposal for sensor assembly.',
                },
                [
                    {'product_id': p_opt.id, 'quantity': 2, 'unit_price': '$1,250.00', 'description': ''},
                    {'product_id': p_brk.id, 'quantity': 2, 'unit_price': '$85.00', 'description': ''},
                    {'product_id': p_cal.id, 'quantity': 1, 'unit_price': '$350.00', 'description': ''},
                    {'product_id': p_gnd.id, 'quantity': 1, 'unit_price': '$65.00', 'description': ''},
                ]
            )
            QuoteService.issue_quote(q1.id, quote_terms)

            po1 = PurchaseOrderService.add_po(
                {
                    'client_id': c_acme.id,
                    'bill_to_id': c_acme.id,
                    'po_number': 'ACME-PO-2401',
                    'po_date': po1_date.isoformat(),
                    'quote_id': q1.id,
                    'net_days': '30',
                    'po_type_id': po_direct.id,
                    'note': 'Converted from approved quote.',
                },
                [
                    {'product_id': p_opt.id, 'quantity': 2, 'unit_price': '$1,250.00', 'description': ''},
                    {'product_id': p_brk.id, 'quantity': 2, 'unit_price': '$85.00', 'description': ''},
                    {'product_id': p_cal.id, 'quantity': 1, 'unit_price': '$350.00', 'description': ''},
                    {'product_id': p_gnd.id, 'quantity': 1, 'unit_price': '$65.00', 'description': ''},
                ]
            )
            
            new_cdx1 = make_doc_number('CDX', po1_date, 1)
            po1.order.order_number = new_cdx1
            q1_audit = db.session.execute(
                select(AuditLog).filter_by(target_type='Quote', target_id=q1.id, action='UPDATE')
            ).scalar_one_or_none()
            if q1_audit and q1_audit.changes and 'order_id' in q1_audit.changes:
                q1_audit.changes = {**q1_audit.changes, 'order_id': ['None', new_cdx1]}
            db.session.commit()

            inv1, _, _ = InvoiceService.add_invoice(
                {
                    'client_id': c_acme.id,
                    'bill_to_id': c_acme.id,
                    'po_id': po1.id,
                    'invoice_number': make_doc_number('I', inv1_date, 1),
                    'invoice_date': inv1_date.isoformat(),
                    'net_days': '30',
                    'carrier_id': car_ups.id,
                    'ship_date': inv1_date.isoformat(),
                    'tracking_number': '1Z999AA10123456784',
                    'status': 'draft',
                },
                [
                    {'product_id': item.product_id, 'quantity': item.quantity, 'unit_price': f"${item.agreed_unit_price / 100:,.2f}", 'description': '', 'po_item_id': item.id}
                    for item in po1.items
                ]
            )
            InvoiceService.issue_invoice(inv1.id, invoice_terms)

            PaymentService.add_payment({
                'client_id': c_acme.id,
                'paid_from_id': c_acme.id,
                'po_id': po1.id,
                'invoice_id': inv1.id,
                'payment_number': make_doc_number('P', pay1_date, 1),
                'payment_type_id': pay_wire.id,
                'amount': '$3,080.00',  # $5 short -> triggers auto write-off
                'payment_date': pay1_date.isoformat(),
                'note': 'Wire received $5.00 short of bank fee; auto write-off applied.',
            })

            # Align auto write-off adjustment number with pay1_date
            writeoff = db.session.execute(
                select(Adjustment).filter_by(invoice_id=inv1.id, is_system=True)
            ).scalar_one_or_none()
            if writeoff:
                new_wo_num = make_doc_number('A', pay1_date, 1)
                writeoff.adjustment_number = new_wo_num
                wo_logs = db.session.execute(
                    select(AuditLog).filter_by(target_type='Adjustment', target_id=writeoff.id)
                ).scalars().all()
                for log in wo_logs:
                    log.target_label = new_wo_num
                    if log.changes and 'adjustment_number' in log.changes:
                        log.changes = {**log.changes, 'adjustment_number': [None, new_wo_num]}
                db.session.commit()

            exp1 = ExpenseService.add_expense(
                {
                    'vendor_id': v_pacific.id,
                    'expense_number': make_doc_number('E', exp1_date, 1),
                    'category_id': exp_raw.id,
                    'client_id': c_acme.id,
                    'po_id': po1.id,
                    'invoice_id': inv1.id,
                    'description': 'Sensor housings & brackets for ACME-PO-2401',
                    'expense_date': exp1_date.isoformat(),
                    'status': 'completed',
                },
                [
                    {'item': 'Optical sensor housing', 'catalog_number': 'PC-881', 'quantity': 2, 'unit_price': '$420.00', 'description': ''},
                    {'item': 'Stainless bracket blank', 'catalog_number': 'PC-104', 'quantity': 2, 'unit_price': '$25.00', 'description': ''},
                ]
            )
            ExpenseService.issue_expense(exp1.id, po_terms)

            # --- ORDER 2: Invoiced (Awaiting Payment) ---
            po2_date = rel_date(today, 1, 5)
            exp2_date = rel_date(today, 1, 8)
            inv2_date = rel_date(today, 1, 15)

            po2 = PurchaseOrderService.add_po(
                {
                    'client_id': c_mwr.id,
                    'bill_to_id': c_mwr.id,
                    'po_number': 'MWR-2026-088',
                    'po_date': po2_date.isoformat(),
                    'net_days': '30',
                    'po_type_id': po_direct.id,
                    'note': 'Direct lab PO without prior quote.',
                },
                [
                    {'product_id': p_ctl.id, 'quantity': 1, 'unit_price': '$2,400.00', 'description': ''},
                    {'product_id': p_cbl.id, 'quantity': 2, 'unit_price': '$45.00', 'description': ''},
                    {'product_id': p_ins.id, 'quantity': 1, 'unit_price': '$1,500.00', 'description': ''},
                    {'product_id': p_air.id, 'quantity': 1, 'unit_price': '$145.00', 'description': ''},
                ]
            )
            po2.order.order_number = make_doc_number('CDX', po2_date, 2)
            db.session.commit()

            inv2, _, _ = InvoiceService.add_invoice(
                {
                    'client_id': c_mwr.id,
                    'bill_to_id': c_mwr.id,
                    'po_id': po2.id,
                    'invoice_number': make_doc_number('I', inv2_date, 2),
                    'invoice_date': inv2_date.isoformat(),
                    'net_days': '30',
                    'carrier_id': car_fedex.id,
                    'ship_date': inv2_date.isoformat(),
                    'tracking_number': '748900001234',
                    'status': 'draft',
                },
                [
                    {'product_id': item.product_id, 'quantity': item.quantity, 'unit_price': f"${item.agreed_unit_price / 100:,.2f}", 'description': '', 'po_item_id': item.id}
                    for item in po2.items
                ]
            )
            InvoiceService.issue_invoice(inv2.id, invoice_terms)

            exp2 = ExpenseService.add_expense(
                {
                    'vendor_id': v_heartland.id,
                    'expense_number': make_doc_number('E', exp2_date, 2),
                    'category_id': exp_sub.id,
                    'client_id': c_mwr.id,
                    'po_id': po2.id,
                    'description': 'Custom enclosure machining for MWR-2026-088',
                    'expense_date': exp2_date.isoformat(),
                    'status': 'open',
                },
                [
                    {'item': 'Controller enclosure CNC', 'catalog_number': 'HPM-45', 'quantity': 1, 'unit_price': '$680.00', 'description': ''},
                ]
            )
            ExpenseService.issue_expense(exp2.id, po_terms)

            # --- ORDER 3: Open (Current Month Partial Billing + Prepayment) ---
            po3_date = rel_date(today, 0, 1)
            pay3_date = rel_date(today, 0, 2)
            inv3_date = rel_date(today, 0, 3)

            po3 = PurchaseOrderService.add_po(
                {
                    'client_id': c_sbs.id,
                    'bill_to_id': c_sbs.id,
                    'po_number': 'SBS-PO-774',
                    'po_date': po3_date.isoformat(),
                    'net_days': '30',
                    'po_type_id': po_direct.id,
                    'note': 'Two-shipment order with upfront deposit.',
                },
                [
                    {'product_id': p_opt.id, 'quantity': 4, 'unit_price': '$1,250.00', 'description': ''},
                    {'product_id': p_cbl.id, 'quantity': 4, 'unit_price': '$45.00', 'description': ''},
                ]
            )
            po3.order.order_number = make_doc_number('CDX', po3_date, 3)
            db.session.commit()

            PaymentService.add_payment({
                'client_id': c_sbs.id,
                'paid_from_id': c_sbs.id,
                'po_id': po3.id,
                'invoice_id': '',
                'payment_number': make_doc_number('P', pay3_date, 2),
                'payment_type_id': pay_ach.id,
                'amount': '$2,000.00',
                'payment_date': pay3_date.isoformat(),
                'note': 'Upfront deposit entering order credit pool.',
            })

            inv3, _, _ = InvoiceService.add_invoice(
                {
                    'client_id': c_sbs.id,
                    'bill_to_id': c_sbs.id,
                    'po_id': po3.id,
                    'invoice_number': make_doc_number('I', inv3_date, 3),
                    'invoice_date': inv3_date.isoformat(),
                    'net_days': '30',
                    'carrier_id': car_ups.id,
                    'ship_date': inv3_date.isoformat(),
                    'tracking_number': '1Z999AA10199988877',
                    'status': 'draft',
                },
                [
                    {'product_id': po3.items[0].product_id, 'quantity': 2, 'unit_price': '$1,250.00', 'description': '', 'po_item_id': po3.items[0].id},
                    {'product_id': po3.items[1].product_id, 'quantity': 2, 'unit_price': '$45.00', 'description': '', 'po_item_id': po3.items[1].id},
                    {'product_id': sys_dep.id, 'quantity': 1, 'unit_price': '-$2,000.00', 'description': 'Applied Deposit from current remaining credit', 'po_item_id': None},
                ]
            )
            InvoiceService.issue_invoice(inv3.id, invoice_terms)

            # --- ORDER 4: Open Distributor Deal (Different Bill To) ---
            po4_date = rel_date(today, 0, 1)
            po4 = PurchaseOrderService.add_po(
                {
                    'client_id': c_acme.id,
                    'bill_to_id': c_gld.id,
                    'po_number': 'GLD-8812',
                    'customer_po_number': 'ACME-ENDUSER-409',
                    'po_date': po4_date.isoformat(),
                    'net_days': '45',
                    'po_type_id': po_distributor.id,
                    'note': 'Distributor order billed to Great Lakes Distributors.',
                },
                [
                    {'product_id': p_ctl.id, 'quantity': 1, 'unit_price': '$2,400.00', 'description': ''},
                    {'product_id': p_brk.id, 'quantity': 4, 'unit_price': '$85.00', 'description': ''},
                    {'product_id': p_gnd.id, 'quantity': 1, 'unit_price': '$65.00', 'description': ''},
                ]
            )
            po4.order.order_number = make_doc_number('CDX', po4_date, 4)
            db.session.commit()

            # --- STANDALONE QUOTE (Sent — ready to convert to PO) ---
            q2_date = rel_date(today, 0, 2)
            q2 = QuoteService.add_quote(
                {
                    'client_id': c_mwr.id,
                    'quote_number': make_doc_number('Q', q2_date, 2),
                    'quote_date': q2_date.isoformat(),
                    'expiration_date': (q2_date + timedelta(days=30)).isoformat(),
                    'status': 'draft',
                    'note': 'Open proposal ready to convert into a Purchase Order.',
                },
                [
                    {'product_id': p_opt.id, 'quantity': 1, 'unit_price': '$1,250.00', 'description': ''},
                    {'product_id': p_cal.id, 'quantity': 1, 'unit_price': '$350.00', 'description': ''},
                ]
            )
            QuoteService.issue_quote(q2.id, quote_terms)

            # --- STANDALONE OPEX EXPENSES ---
            opex1_date = rel_date(today, 1, 1)
            opex2_date = rel_date(today, 0, 1)
            ExpenseService.add_expense(
                {
                    'vendor_id': v_cloud.id,
                    'expense_number': make_doc_number('E', opex1_date, 3),
                    'category_id': exp_sw.id,
                    'description': 'Cloud hosting & workspace suite',
                    'expense_date': opex1_date.isoformat(),
                    'status': 'completed',
                },
                [{'item': 'Cloud hosting & workspace suite', 'catalog_number': 'CS-PRO', 'quantity': 1, 'unit_price': '$240.00', 'description': ''}]
            )
            ExpenseService.add_expense(
                {
                    'vendor_id': v_cloud.id,
                    'expense_number': make_doc_number('E', opex2_date, 4),
                    'category_id': exp_sw.id,
                    'description': 'Cloud hosting & workspace suite',
                    'expense_date': opex2_date.isoformat(),
                    'status': 'completed',
                },
                [{'item': 'Cloud hosting & workspace suite', 'catalog_number': 'CS-PRO', 'quantity': 1, 'unit_price': '$240.00', 'description': ''}]
            )

            # --- MANUAL ADJUSTMENTS ---
            adj1_date = rel_date(today, 1, 28)
            adj2_date = rel_date(today, 1, 2)
            AdjustmentService.add_adjustment({
                'description': 'Monthly Bank Interest',
                'adjustment_number': make_doc_number('A', adj1_date, 2),
                'category_id': adj_int.id,
                'amount': '$45.00',
                'adjustment_date': adj1_date.isoformat(),
                'note': 'Savings sweep interest credit.',
            })
            AdjustmentService.add_adjustment({
                'description': 'Wire Transfer Fee',
                'adjustment_number': make_doc_number('A', adj2_date, 3),
                'category_id': adj_fee.id,
                'amount': '-$15.00',
                'adjustment_date': adj2_date.isoformat(),
                'note': 'Incoming wire handling fee.',
            })

        print("Demo sandbox seed complete.")


if __name__ == '__main__':
    seed_demo()