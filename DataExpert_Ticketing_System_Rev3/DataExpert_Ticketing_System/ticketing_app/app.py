import os
import base64
import gradio as gr
import psycopg
from datetime import datetime
from databricks.sdk import WorkspaceClient

# Initialize Databricks client
w = WorkspaceClient()

# Helper function to decode base64-encoded secrets
def get_secret_value(scope: str, key: str) -> str:
    """Retrieve and decode a secret from Databricks Secrets."""
    response = w.secrets.get_secret(scope=scope, key=key)
    # Secrets API returns base64-encoded values
    return base64.b64decode(response.value).decode('utf-8')

# Lakebase connection parameters from Databricks Secrets (secure)
DATABASE_NAME = get_secret_value(scope="lakebase-credentials", key="lakebase-database")
ENDPOINT_HOST = get_secret_value(scope="lakebase-credentials", key="lakebase-endpoint")
DB_USER = get_secret_value(scope="lakebase-credentials", key="lakebase-user")
DB_PASSWORD = get_secret_value(scope="lakebase-credentials", key="lakebase-password")

# Modern CSS styling
CUSTOM_CSS = """
.gradio-container {
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Roboto', sans-serif !important;
    max-width: 1400px !important;
    margin: auto;
}

h1, h2, h3 {
    font-weight: 700;
    letter-spacing: -0.03em;
}
"""

def get_connection():
    """Get a Postgres connection using dedicated Lakebase user credentials."""
    conn = psycopg.connect(
        host=ENDPOINT_HOST,
        port=5432,
        dbname=DATABASE_NAME,
        user=DB_USER,
        password=DB_PASSWORD,
        sslmode="require"
    )
    return conn

def get_ticket_statistics():
    """Get ticket statistics for the dashboard."""
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM tickets;")
            total = cur.fetchone()[0]
            
            cur.execute("""
                SELECT status, COUNT(*) 
                FROM tickets 
                GROUP BY status 
                ORDER BY status;
            """)
            status_counts = dict(cur.fetchall())
            
            cur.execute("""
                SELECT priority, COUNT(*) 
                FROM tickets 
                GROUP BY priority 
                ORDER BY CASE priority 
                    WHEN 'high' THEN 1 
                    WHEN 'medium' THEN 2 
                    WHEN 'low' THEN 3 
                END;
            """)
            priority_counts = dict(cur.fetchall())
        
        conn.close()
        
        stats_html = f"""
        <div style='padding: 32px; background: linear-gradient(135deg, #6366f1 0%, #8b5cf6 100%); border-radius: 16px; box-shadow: 0 10px 30px rgba(99, 102, 241, 0.3); color: white;'>
            <h2 style='margin: 0 0 24px 0; text-align: center; font-size: 24px; font-weight: 700;'>📊 Dashboard Overview</h2>
            <div style='display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 16px; margin-bottom: 24px;'>
                <div style='text-align: center; background: rgba(255,255,255,0.1); padding: 20px; border-radius: 12px; backdrop-filter: blur(10px);'>
                    <div style='font-size: 42px; font-weight: 800; margin-bottom: 4px;'>{total}</div>
                    <div style='font-size: 13px; opacity: 0.95; font-weight: 500;'>Total Tickets</div>
                </div>
                <div style='text-align: center; background: rgba(59, 130, 246, 0.25); padding: 20px; border-radius: 12px;'>
                    <div style='font-size: 42px; font-weight: 800; margin-bottom: 4px;'>{status_counts.get('open', 0)}</div>
                    <div style='font-size: 13px; opacity: 0.95; font-weight: 500;'>🔵 Open</div>
                </div>
                <div style='text-align: center; background: rgba(245, 158, 11, 0.25); padding: 20px; border-radius: 12px;'>
                    <div style='font-size: 42px; font-weight: 800; margin-bottom: 4px;'>{status_counts.get('in_progress', 0)}</div>
                    <div style='font-size: 13px; opacity: 0.95; font-weight: 500;'>🟡 In Progress</div>
                </div>
                <div style='text-align: center; background: rgba(16, 185, 129, 0.25); padding: 20px; border-radius: 12px;'>
                    <div style='font-size: 42px; font-weight: 800; margin-bottom: 4px;'>{status_counts.get('resolved', 0)}</div>
                    <div style='font-size: 13px; opacity: 0.95; font-weight: 500;'>🟢 Resolved</div>
                </div>
            </div>
            <div style='border-top: 1px solid rgba(255,255,255,0.2); padding-top: 20px; display: flex; justify-content: space-around; flex-wrap: wrap; gap: 12px;'>
                <div style='text-align: center;'>
                    <div style='font-size: 32px; font-weight: 700; margin-bottom: 4px;'>{priority_counts.get('high', 0)}</div>
                    <div style='font-size: 13px; opacity: 0.9;'>🔴 High</div>
                </div>
                <div style='text-align: center;'>
                    <div style='font-size: 32px; font-weight: 700; margin-bottom: 4px;'>{priority_counts.get('medium', 0)}</div>
                    <div style='font-size: 13px; opacity: 0.9;'>🟠 Medium</div>
                </div>
                <div style='text-align: center;'>
                    <div style='font-size: 32px; font-weight: 700; margin-bottom: 4px;'>{priority_counts.get('low', 0)}</div>
                    <div style='font-size: 13px; opacity: 0.9;'>🟢 Low</div>
                </div>
            </div>
        </div>
        """
        return stats_html
    except Exception as e:
        return f"<div style='padding: 20px; background: #fee2e2; border-radius: 10px; color: #991b1b;'>⚠️ Error: {str(e)}</div>"

def get_all_tickets(status_filter="all", priority_filter="all"):
    """Fetch all tickets with optional filtering."""
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            query = """
                SELECT ticket_id, title, status, priority, created_by, created_at 
                FROM tickets 
                WHERE 1=1
            """
            params = []
            
            if status_filter != "all":
                query += " AND status = %s"
                params.append(status_filter)
            
            if priority_filter != "all":
                query += " AND priority = %s"
                params.append(priority_filter)
            
            query += " ORDER BY ticket_id DESC;"
            
            cur.execute(query, params)
            tickets = cur.fetchall()
        conn.close()
        
        if not tickets:
            return "<div style='padding: 32px; text-align: center; background: #f9fafb; border-radius: 12px; border: 2px dashed #d1d5db;'><p style='color: #6b7280; font-size: 16px; margin: 0;'>📭 No tickets found</p></div>"
        
        # Format as modern HTML table
        html = "<div style='overflow-x: auto; border-radius: 12px; box-shadow: 0 2px 8px rgba(0,0,0,0.08);'><table style='width: 100%; border-collapse: collapse; background: white;'>"
        html += "<thead><tr style='background: linear-gradient(135deg, #f3f4f6 0%, #e5e7eb 100%);'>"
        html += "<th style='padding: 16px; text-align: left; font-weight: 700; font-size: 13px; text-transform: uppercase; color: #374151;'>ID</th>"
        html += "<th style='padding: 16px; text-align: left; font-weight: 700; font-size: 13px; text-transform: uppercase; color: #374151;'>Title</th>"
        html += "<th style='padding: 16px; text-align: left; font-weight: 700; font-size: 13px; text-transform: uppercase; color: #374151;'>Status</th>"
        html += "<th style='padding: 16px; text-align: left; font-weight: 700; font-size: 13px; text-transform: uppercase; color: #374151;'>Priority</th>"
        html += "<th style='padding: 16px; text-align: left; font-weight: 700; font-size: 13px; text-transform: uppercase; color: #374151;'>Created By</th>"
        html += "<th style='padding: 16px; text-align: left; font-weight: 700; font-size: 13px; text-transform: uppercase; color: #374151;'>Date</th>"
        html += "</tr></thead><tbody>"
        
        for idx, ticket in enumerate(tickets):
            ticket_id, title, status, priority, created_by, created_at = ticket
            
            status_colors = {
                'open': '#3b82f6',
                'in_progress': '#f59e0b',
                'resolved': '#10b981',
                'closed': '#6b7280'
            }
            status_color = status_colors.get(status, '#6b7280')
            
            priority_colors = {
                'high': '#ef4444',
                'medium': '#f97316',
                'low': '#22c55e'
            }
            priority_color = priority_colors.get(priority, '#6b7280')
            
            row_bg = '#ffffff' if idx % 2 == 0 else '#f9fafb'
            html += f"<tr style='border-bottom: 1px solid #e5e7eb; background: {row_bg};'>"
            html += f"<td style='padding: 16px;'><span style='font-weight: 700; color: #6366f1; font-family: monospace;'>#{ticket_id}</span></td>"
            html += f"<td style='padding: 16px; color: #111827; font-weight: 500;'>{title}</td>"
            html += f"<td style='padding: 16px;'><span style='background: {status_color}; color: white; padding: 6px 12px; border-radius: 20px; font-size: 12px; font-weight: 600;'>{status.replace('_', ' ').title()}</span></td>"
            html += f"<td style='padding: 16px;'><span style='background: {priority_color}; color: white; padding: 6px 12px; border-radius: 20px; font-size: 12px; font-weight: 600;'>{priority.title()}</span></td>"
            html += f"<td style='padding: 16px; color: #6b7280; font-size: 14px;'>{created_by}</td>"
            html += f"<td style='padding: 16px; color: #6b7280; font-size: 14px;'>{created_at.strftime('%Y-%m-%d %H:%M')}</td>"
            html += "</tr>"
        
        html += "</tbody></table></div>"
        return html
        
    except Exception as e:
        return f"<div style='padding: 20px; background: #fee2e2; border-radius: 10px; color: #991b1b;'>⚠️ Error: {str(e)}</div>"

def get_ticket_details(ticket_id):
    """Get details of a specific ticket including its messages."""
    if not ticket_id:
        return "<div style='padding: 20px; background: #fef3c7; border-radius: 10px; color: #92400e;'>⚠️ Please enter a ticket ID</div>", ""
    
    try:
        ticket_id = int(ticket_id)
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ticket_id, title, status, priority, created_by, created_at 
                FROM tickets 
                WHERE ticket_id = %s;
            """, (ticket_id,))
            ticket = cur.fetchone()
            
            if not ticket:
                conn.close()
                return "<div style='padding: 20px; background: #fee2e2; border-radius: 10px; color: #991b1b;'>❌ Ticket not found</div>", ""
            
            cur.execute("""
                SELECT message_id, message_text, author, created_at 
                FROM ticket_messages 
                WHERE ticket_id = %s 
                ORDER BY created_at ASC;
            """, (ticket_id,))
            messages = cur.fetchall()
        
        conn.close()
        
        tid, title, status, priority, created_by, created_at = ticket
        
        status_colors = {
            'open': '#3b82f6',
            'in_progress': '#f59e0b',
            'resolved': '#10b981',
            'closed': '#6b7280'
        }
        status_color = status_colors.get(status, '#6b7280')
        
        priority_colors = {
            'high': '#ef4444',
            'medium': '#f97316',
            'low': '#22c55e'
        }
        priority_color = priority_colors.get(priority, '#6b7280')
        
        ticket_html = f"""
        <div style='padding: 28px; background: linear-gradient(135deg, #f9fafb 0%, #ffffff 100%); border-radius: 16px; border: 2px solid #e5e7eb; box-shadow: 0 4px 12px rgba(0,0,0,0.08);'>
            <h2 style='margin: 0 0 16px 0; color: #111827; font-size: 22px; font-weight: 800;'>🎫 Ticket #{tid}</h2>
            <h3 style='margin: 0 0 16px 0; color: #374151; font-size: 18px; font-weight: 600;'>{title}</h3>
            <div style='display: flex; gap: 12px; margin-bottom: 20px; flex-wrap: wrap;'>
                <span style='background: {status_color}; color: white; padding: 8px 16px; border-radius: 24px; font-size: 13px; font-weight: 700;'>{status.replace('_', ' ').title()}</span>
                <span style='background: {priority_color}; color: white; padding: 8px 16px; border-radius: 24px; font-size: 13px; font-weight: 700;'>{priority.title()} Priority</span>
            </div>
            <div style='background: white; padding: 16px; border-radius: 8px; border: 1px solid #e5e7eb;'>
                <p style='margin: 0 0 8px 0; color: #6b7280; font-size: 14px;'><strong>Created by:</strong> {created_by}</p>
                <p style='margin: 0; color: #6b7280; font-size: 14px;'><strong>Created at:</strong> {created_at.strftime('%Y-%m-%d %H:%M')}</p>
            </div>
        </div>
        """
        
        if not messages:
            messages_html = "<div style='padding: 24px; background: #fef3c7; border-radius: 12px; color: #92400e; text-align: center;'>💬 No messages yet</div>"
        else:
            messages_html = "<div style='margin-top: 20px;'>"
            for msg_id, msg_text, author, msg_created_at in messages:
                messages_html += f"""
                <div style='padding: 20px; background: white; border-left: 4px solid #6366f1; border-radius: 12px; margin-bottom: 16px; box-shadow: 0 2px 8px rgba(0,0,0,0.06);'>
                    <div style='display: flex; justify-content: space-between; margin-bottom: 12px;'>
                        <strong style='color: #6366f1; font-size: 15px;'>{author}</strong>
                        <span style='color: #9ca3af; font-size: 13px;'>{msg_created_at.strftime('%Y-%m-%d %H:%M')}</span>
                    </div>
                    <p style='margin: 0; color: #374151; line-height: 1.6;'>{msg_text}</p>
                </div>
                """
            messages_html += "</div>"
        
        return ticket_html, messages_html
        
    except ValueError:
        return "<div style='padding: 20px; background: #fee2e2; border-radius: 10px; color: #991b1b;'>❌ Invalid ticket ID</div>", ""
    except Exception as e:
        return f"<div style='padding: 20px; background: #fee2e2; border-radius: 10px; color: #991b1b;'>⚠️ Error: {str(e)}</div>", ""

def create_ticket(title, priority, created_by):
    """Create a new support ticket."""
    if not title or not title.strip():
        return "❌ Error: Title is required"
    if not created_by or not created_by.strip():
        return "❌ Error: Email is required"
    if "@" not in created_by:
        return "❌ Error: Invalid email"
    if len(title) > 255:
        return "❌ Error: Title too long (max 255 chars)"
    
    try:
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO tickets (title, status, priority, created_by) 
                VALUES (%s, 'open', %s, %s) 
                RETURNING ticket_id;
            """, (title.strip(), priority, created_by.strip()))
            ticket_id = cur.fetchone()[0]
            conn.commit()
        conn.close()
        return f"✅ Ticket #{ticket_id} created successfully!"
    except Exception as e:
        return f"❌ Error: {str(e)}"

def add_message(ticket_id, message_text, author):
    """Add a message to an existing ticket."""
    if not ticket_id:
        return "❌ Error: Ticket ID required"
    if not message_text or not message_text.strip():
        return "❌ Error: Message required"
    if not author or not author.strip():
        return "❌ Error: Email required"
    if "@" not in author:
        return "❌ Error: Invalid email"
    
    try:
        ticket_id = int(ticket_id)
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT ticket_id FROM tickets WHERE ticket_id = %s;", (ticket_id,))
            if not cur.fetchone():
                conn.close()
                return f"❌ Ticket #{ticket_id} not found"
            
            cur.execute("""
                INSERT INTO ticket_messages (ticket_id, message_text, author) 
                VALUES (%s, %s, %s) 
                RETURNING message_id;
            """, (ticket_id, message_text.strip(), author.strip()))
            message_id = cur.fetchone()[0]
            conn.commit()
        conn.close()
        return f"✅ Message added to ticket #{ticket_id}"
    except ValueError:
        return "❌ Invalid ticket ID"
    except Exception as e:
        return f"❌ Error: {str(e)}"

def update_status(ticket_id, new_status):
    """Update the status of a ticket."""
    if not ticket_id:
        return "❌ Error: Ticket ID required"
    
    try:
        ticket_id = int(ticket_id)
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("SELECT ticket_id, status FROM tickets WHERE ticket_id = %s;", (ticket_id,))
            result = cur.fetchone()
            if not result:
                conn.close()
                return f"❌ Ticket #{ticket_id} not found"
            
            old_status = result[1]
            cur.execute("UPDATE tickets SET status = %s WHERE ticket_id = %s;", (new_status, ticket_id))
            conn.commit()
        conn.close()
        return f"✅ Ticket #{ticket_id} updated: '{old_status}' → '{new_status}'"
    except ValueError:
        return "❌ Invalid ticket ID"
    except Exception as e:
        return f"❌ Error: {str(e)}"

def delete_ticket(ticket_id):
    """Show confirmation for ticket deletion."""
    if not ticket_id:
        return "⚠️ Enter a ticket ID", gr.update(visible=False)
    
    try:
        ticket_id = int(ticket_id)
        conn = get_connection()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT ticket_id, title, status, created_by
                FROM tickets 
                WHERE ticket_id = %s;
            """, (ticket_id,))
            result = cur.fetchone()
            
            if not result:
                conn.close()
                return f"❌ Ticket #{ticket_id} not found", gr.update(visible=False)
            
            tid, title, status, created_by = result
            
            cur.execute("SELECT COUNT(*) FROM ticket_messages WHERE ticket_id = %s;", (ticket_id,))
            message_count = cur.fetchone()[0]
            
            confirm_html = f"""
            <div style='padding: 28px; background: linear-gradient(135deg, #fee2e2 0%, #fecaca 100%); border-radius: 16px; border: 3px solid #dc2626; box-shadow: 0 8px 24px rgba(220, 38, 38, 0.25);'>
                <h3 style='margin: 0 0 20px 0; color: #991b1b; font-size: 22px; font-weight: 800;'>⚠️ Confirm Deletion</h3>
                <div style='background: white; padding: 20px; border-radius: 12px; margin-bottom: 20px;'>
                    <p style='margin: 0 0 8px 0; color: #000000;'><strong style='color: #000000;'>Ticket:</strong> #{tid} - {title}</p>
                    <p style='margin: 0 0 8px 0; color: #000000;'><strong style='color: #000000;'>Status:</strong> {status.replace('_', ' ').title()}</p>
                    <p style='margin: 0 0 8px 0; color: #000000;'><strong style='color: #000000;'>Created by:</strong> {created_by}</p>
                    <p style='margin: 0; color: #000000;'><strong style='color: #000000;'>Messages:</strong> {message_count}</p>
                </div>
                <div style='background: #fef2f2; padding: 20px; border-radius: 12px; border: 2px solid #dc2626;'>
                    <p style='margin: 0 0 8px 0; color: #991b1b; font-weight: 700; font-size: 16px;'>🚨 This cannot be undone!</p>
                    <p style='margin: 0; color: #7f1d1d; font-size: 14px;'>This will permanently delete the ticket and all {message_count} message(s).</p>
                </div>
                <div style='margin-top: 20px; padding: 16px; background: white; border-radius: 12px;'>
                    <p style='margin: 0; color: #000000; font-size: 14px; font-weight: 600;'>👇 Click "Confirm Delete" below to proceed</p>
                </div>
            </div>
            """
            conn.close()
            return confirm_html, gr.update(visible=True)
        
    except ValueError:
        return "❌ Invalid ticket ID", gr.update(visible=False)
    except Exception as e:
        return f"❌ Error: {str(e)}", gr.update(visible=False)

def confirm_delete_ticket(ticket_id):
    """Execute ticket deletion after confirmation."""
    try:
        ticket_id = int(ticket_id)
        conn = get_connection()
        with conn.cursor() as cur:
            # Delete ticket only - messages are automatically deleted via ON DELETE CASCADE
            cur.execute("DELETE FROM tickets WHERE ticket_id = %s;", (ticket_id,))
            
            if cur.rowcount == 0:
                conn.close()
                return f"❌ Ticket #{ticket_id} not found"
            
            conn.commit()
        conn.close()
        return f"✅ Ticket #{ticket_id} deleted permanently (messages removed via CASCADE)"
    except Exception as e:
        return f"❌ Error: {str(e)}"

# Build Gradio Interface
with gr.Blocks(title="DataExpert Support Ticket System", theme=gr.themes.Soft(), css=CUSTOM_CSS) as demo:
    gr.Markdown("""
    # 🎫 DataExpert Support Ticket System
    ### Powered by Lakebase Postgres & Databricks Apps
    """)
    
    with gr.Row():
        stats_display = gr.HTML(value=get_ticket_statistics(), label="")
    
    gr.Markdown("---")
    
    with gr.Tabs():
        with gr.Tab("📋 View All Tickets"):
            gr.Markdown("### Filter and browse tickets")
            with gr.Row():
                status_filter = gr.Dropdown(
                    choices=["all", "open", "in_progress", "resolved", "closed"],
                    value="all",
                    label="Status"
                )
                priority_filter = gr.Dropdown(
                    choices=["all", "high", "medium", "low"],
                    value="all",
                    label="Priority"
                )
                refresh_btn = gr.Button("🔄 Refresh", variant="primary", scale=0)
            
            tickets_display = gr.HTML(value=get_all_tickets())
            
            def refresh_tickets(status, priority):
                return get_all_tickets(status, priority), get_ticket_statistics()
            
            refresh_btn.click(fn=refresh_tickets, inputs=[status_filter, priority_filter], outputs=[tickets_display, stats_display])
            status_filter.change(fn=refresh_tickets, inputs=[status_filter, priority_filter], outputs=[tickets_display, stats_display])
            priority_filter.change(fn=refresh_tickets, inputs=[status_filter, priority_filter], outputs=[tickets_display, stats_display])
        
        with gr.Tab("🔍 View Details"):
            gr.Markdown("### View ticket details and messages")
            with gr.Row():
                view_ticket_id = gr.Textbox(label="Ticket ID", placeholder="Enter number", scale=3)
                view_btn = gr.Button("🔍 View", variant="primary", scale=1)
            
            ticket_info = gr.HTML()
            messages_display = gr.HTML()
            
            view_btn.click(fn=get_ticket_details, inputs=[view_ticket_id], outputs=[ticket_info, messages_display])
        
        with gr.Tab("➕ Create Ticket"):
            gr.Markdown("### Create a new ticket")
            new_title = gr.Textbox(label="Title", placeholder="Describe your issue", max_lines=2)
            new_priority = gr.Dropdown(choices=["low", "medium", "high"], value="medium", label="Priority")
            new_created_by = gr.Textbox(label="Your Email", placeholder="email@example.com")
            create_btn = gr.Button("➕ Create", variant="primary")
            create_output = gr.Textbox(label="Result", interactive=False)
            
            def create_and_refresh(title, priority, email):
                result = create_ticket(title, priority, email)
                stats = get_ticket_statistics()
                tickets = get_all_tickets()
                return result, stats, tickets, "", "medium", ""
            
            create_btn.click(fn=create_and_refresh, inputs=[new_title, new_priority, new_created_by], 
                           outputs=[create_output, stats_display, tickets_display, new_title, new_priority, new_created_by])
        
        with gr.Tab("💬 Add Message"):
            gr.Markdown("### Add message to ticket")
            msg_ticket_id = gr.Textbox(label="Ticket ID", placeholder="Enter number")
            msg_text = gr.Textbox(label="Message", placeholder="Type message...", lines=4)
            msg_author = gr.Textbox(label="Your Email", placeholder="email@example.com")
            msg_btn = gr.Button("💬 Send", variant="primary")
            msg_output = gr.Textbox(label="Result", interactive=False)
            
            def add_msg_and_clear(ticket_id, message, author):
                result = add_message(ticket_id, message, author)
                return result, "", "", ""
            
            msg_btn.click(fn=add_msg_and_clear, inputs=[msg_ticket_id, msg_text, msg_author],
                        outputs=[msg_output, msg_ticket_id, msg_text, msg_author])
        
        with gr.Tab("🔄 Update Status"):
            gr.Markdown("### Update ticket status")
            status_ticket_id = gr.Textbox(label="Ticket ID", placeholder="Enter number")
            new_status_dropdown = gr.Dropdown(choices=["open", "in_progress", "resolved", "closed"], value="open", label="New Status")
            status_btn = gr.Button("🔄 Update", variant="primary")
            status_output = gr.Textbox(label="Result", interactive=False)
            
            def update_and_refresh(ticket_id, status):
                result = update_status(ticket_id, status)
                stats = get_ticket_statistics()
                tickets = get_all_tickets()
                return result, stats, tickets, ""
            
            status_btn.click(fn=update_and_refresh, inputs=[status_ticket_id, new_status_dropdown],
                           outputs=[status_output, stats_display, tickets_display, status_ticket_id])
        
        with gr.Tab("🗑️ Delete Ticket"):
            gr.Markdown("### Permanently delete a ticket")
            gr.Markdown("⚠️ **Warning:** This action cannot be undone")
            
            delete_ticket_id = gr.Textbox(label="Ticket ID", placeholder="Enter number")
            check_delete_btn = gr.Button("🔍 Check Ticket", variant="secondary")
            delete_confirmation = gr.HTML()
            confirm_delete_btn = gr.Button("🗑️ Confirm Delete", variant="stop", visible=False)
            delete_output = gr.Textbox(label="Result", interactive=False)
            
            def delete_and_refresh(ticket_id):
                result = confirm_delete_ticket(ticket_id)
                stats = get_ticket_statistics()
                tickets = get_all_tickets()
                return result, stats, tickets, "", "", gr.update(visible=False)
            
            check_delete_btn.click(fn=delete_ticket, inputs=[delete_ticket_id], outputs=[delete_confirmation, confirm_delete_btn])
            confirm_delete_btn.click(fn=delete_and_refresh, inputs=[delete_ticket_id],
                                   outputs=[delete_output, stats_display, tickets_display, delete_ticket_id, delete_confirmation, confirm_delete_btn])
    
    gr.Markdown("""
    ---
    <div style='text-align: center; padding: 20px; background: #f9fafb; border-radius: 12px;'>
        <p style='color: #374151; font-weight: 700; margin: 0 0 4px 0;'>DataExpert Ticketing System v2.0</p>
        <p style='color: #6b7280; font-size: 13px; margin: 0;'>Built with Databricks Apps + Lakebase Postgres</p>
    </div>
    """)

if __name__ == "__main__":
    port = int(os.environ.get("DATABRICKS_APP_PORT", 8000))
    demo.launch(server_name="0.0.0.0", server_port=port)
